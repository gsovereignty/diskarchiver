"""Resumed-generation error tally == committed truth (WR-02 / FR-R1 / NFR-2 / G1).

On a RESUMED scan, a prior-run error file (hash NULL, ``error`` set) is a member of
``skip_paths`` (predicate ``hash IS NOT NULL OR error IS NOT NULL``) and is skipped in
``pipeline._handle`` BEFORE the in-memory ``stats.errors`` counter increments. If the
terminal ``UPDATE scans SET ... errors=?`` trusted that this-run counter it would
overwrite the row with ``0`` — discarding the prior-run error while the durable
``files.error`` row persists, so the ``scans`` summary and the emitted ``scan`` event
would disagree with the ``files`` table that IS the G1 completeness proof.

This test drives a real two-generation resume in-process (no subprocess/kill needed):
generation 1 records one durable error row (a chmod-000 unreadable file); the scan row
is forced back to ``running`` so generation 2 RESUMES the same ``scan_id`` and skips the
error file. It asserts the WR-02 fix: ``scans.errors``, ``scans.files_seen`` and the
``scan`` audit event are ALL derived from committed truth, so they equal the ``files``
table counts even though the this-run tally undercounts to 0.
"""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import pytest
from click.testing import CliRunner

from diskarchiver.cli import main

pytestmark = pytest.mark.skipif(
    hasattr(os, "geteuid") and os.geteuid() == 0,
    reason="root bypasses filesystem permissions, so a chmod-000 file stays readable",
)


def _install_fake_platform(monkeypatch, fake_platform) -> None:
    monkeypatch.setattr(
        "diskarchiver.platform.get_platform", lambda: fake_platform, raising=False
    )


def _query(catalog: Path, sql: str, params=()):
    conn = sqlite3.connect(f"file:{catalog}?mode=ro", uri=True)
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def test_resumed_generation_error_tally_matches_committed_truth(
    tmp_path, cli_runner: CliRunner, fake_platform, monkeypatch
):
    # ── build a tree: several readable files + ONE chmod-000 file (open-time EACCES
    #    at hash time → a durable files.error row) ───────────────────────────────
    src = tmp_path / "src"
    src.mkdir()
    for i in range(4):
        (src / f"ok_{i}.txt").write_bytes(f"readable content {i}\n".encode())
    bad = src / "locked.bin"
    bad.write_bytes(b"you cannot read me\n")
    os.chmod(bad, 0o000)

    catalog = tmp_path / "catalog.sqlite"
    config = tmp_path / "diskarchiver.toml"
    # Small batches so each row commits promptly (the committed batch is the checkpoint).
    config.write_text(
        f'catalog_path = "{catalog}"\n\n[pipeline]\nbatch_rows = 2\nbatch_seconds = 0.05\n'
    )

    _install_fake_platform(monkeypatch, fake_platform)
    cfg = ["--config", os.fspath(config)]
    try:
        assert (
            cli_runner.invoke(
                main, [*cfg, "register", os.fspath(src), "tally usb", "--slug", "tally"]
            ).exit_code
            == 0
        )
        assert (
            cli_runner.invoke(
                main, [*cfg, "attach", os.fspath(src), "--confirm", "tally"]
            ).exit_code
            == 0
        )

        (drive_id,) = _query(catalog, "SELECT id FROM drives WHERE slug='tally'")[0]

        # ── generation 1: a full scan records exactly one error row ─────────────
        r1 = cli_runner.invoke(main, [*cfg, "scan", "tally"])
        assert r1.exit_code == 0, r1.output
        (scan_id,) = _query(catalog, "SELECT id FROM scans WHERE drive_id=?", (drive_id,))[0]
        (g1_errors,) = _query(
            catalog, "SELECT errors FROM scans WHERE id=?", (scan_id,)
        )[0]
        assert g1_errors == 1

        # ── force a RESUMABLE generation: reopen the same scan_id ───────────────
        conn = sqlite3.connect(os.fspath(catalog))
        try:
            conn.execute("UPDATE scans SET status='running' WHERE id=?", (scan_id,))
            conn.commit()
        finally:
            conn.close()

        # ── generation 2 RESUMES scan_id: the error file (error IS NOT NULL) is a
        #    skip_paths member and is skipped BEFORE any this-run errors increment,
        #    so the in-memory tally would be 0 — committed truth must still report 1.
        r2 = cli_runner.invoke(main, [*cfg, "scan", "tally"])
        assert r2.exit_code == 0, r2.output
    finally:
        os.chmod(bad, 0o644)  # restore so tmp cleanup can remove the tree

    # resume continued the SAME generation (no fresh scans row).
    scan_rows = _query(catalog, "SELECT id FROM scans WHERE drive_id=?", (drive_id,))
    assert len(scan_rows) == 1
    assert scan_rows[0][0] == scan_id

    # (a) scans.errors == 1 (NOT the undercounted this-run 0) and equals the committed
    #     count of error rows for the generation — the files table IS the G1 proof.
    (scan_errors,) = _query(
        catalog, "SELECT errors FROM scans WHERE id=?", (scan_id,)
    )[0]
    (file_errors,) = _query(
        catalog,
        "SELECT count(*) FROM files WHERE scan_id=? AND error IS NOT NULL",
        (scan_id,),
    )[0]
    assert scan_errors == 1
    assert scan_errors == file_errors

    # (b) scans.files_seen equals the committed count of files rows for the generation.
    (scan_files_seen,) = _query(
        catalog, "SELECT files_seen FROM scans WHERE id=?", (scan_id,)
    )[0]
    (file_rows,) = _query(
        catalog, "SELECT count(*) FROM files WHERE scan_id=?", (scan_id,)
    )[0]
    assert scan_files_seen == file_rows
    assert scan_files_seen == 5  # 4 readable + 1 error row

    # (c) committed truth flows to the audit event too: the latest `scan` event's
    #     detail.errors equals 1, agreeing with the scans row and the files table.
    (detail,) = _query(
        catalog,
        "SELECT detail FROM events WHERE kind='scan' AND subject='tally' "
        "ORDER BY id DESC LIMIT 1",
    )[0]
    event = json.loads(detail)
    assert event["errors"] == 1
    assert event["files_seen"] == 5
