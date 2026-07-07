"""``capture`` command lifecycle: status advance, FR-R4 events, FR-S9, FR-I5 fallback.

Exercises the full ``commands/capture.run`` through the CLI on a
registered+attached fixture drive: fused (preflight-passed destination) stages
keep objects and advances ``drives.status`` to ``classified`` with evented
transitions and an FR-S9 summary; destination-absent degrades to index-only (no
CAS writes, status ≤ classified); and a mid-run destination failure leaves the
generation resumable with a clean ClickException.
"""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import click
import pytest
from click.testing import CliRunner

from diskarchiver.cli import main
from diskarchiver.commands import capture as capture_cmd

_NOW = "2026-07-07T00:00:00Z"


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


def _seed_preflight_pass(catalog: Path, dest: str) -> None:
    conn = sqlite3.connect(os.fspath(catalog))
    try:
        conn.execute(
            "INSERT INTO events (at, actor, kind, subject, detail) VALUES (?,?,?,?,?)",
            (_NOW, "diskarchiver", "preflight-dest", os.path.abspath(dest),
             json.dumps({"verdict": "pass"})),
        )
        conn.commit()
    finally:
        conn.close()


def _build_src(tmp_path: Path) -> Path:
    src = tmp_path / "src"
    (src / "docs").mkdir(parents=True)
    (src / "photo.txt").write_bytes(b"a user photo caption\n" * 20)
    (src / "docs" / "notes.md").write_bytes(b"# notes\nbody body body\n" * 10)
    (src / ".DS_Store").write_bytes(b"\x00 finder junk\n")  # file-level skip
    return src


def _register_attach(cli_runner, cfg, src, slug):
    r1 = cli_runner.invoke(main, [*cfg, "register", os.fspath(src), "cap usb", "--slug", slug])
    assert r1.exit_code == 0, r1.output
    r2 = cli_runner.invoke(main, [*cfg, "attach", os.fspath(src), "--confirm", slug])
    assert r2.exit_code == 0, r2.output


def test_fused_capture_stages_and_advances_to_classified(
    tmp_path, cli_runner: CliRunner, fake_platform, monkeypatch, cas_dest
):
    src = _build_src(tmp_path)
    catalog = tmp_path / "catalog.sqlite"
    config = tmp_path / "diskarchiver.toml"
    config.write_text(
        f'catalog_path = "{catalog}"\n'
        f'destination = "{cas_dest}"\n\n'
        f"[pipeline]\nbatch_rows = 4\nbatch_seconds = 0.05\n"
    )
    _install_fake_platform(monkeypatch, fake_platform)
    cfg = ["--config", os.fspath(config)]
    _register_attach(cli_runner, cfg, src, "cap")
    _seed_preflight_pass(catalog, os.fspath(cas_dest))

    r = cli_runner.invoke(main, [*cfg, "capture", "cap"])
    assert r.exit_code == 0, r.output

    # Status advanced registered → scanned → classified (FR-D4).
    (status,) = _query(catalog, "SELECT status FROM drives WHERE slug='cap'")[0]
    assert status == "classified"

    # Keep objects were staged in the CAS (fused tee), and the files exist on disk.
    staged = _query(catalog, "SELECT hash FROM objects WHERE state='staged'")
    assert len(staged) >= 2  # photo.txt + notes.md (the .DS_Store junk is not teed)
    from diskarchiver.cas import store as cas_store

    staging_root = os.path.join(os.fspath(cas_dest), "staging")
    for (h,) in staged:
        assert os.path.exists(cas_store.cas_object_path(staging_root, h))

    # FR-R4 events exist and are timestamped for each transition.
    kinds = [
        row[0]
        for row in _query(
            catalog, "SELECT kind FROM events WHERE subject='cap' ORDER BY id"
        )
    ]
    assert "capture-open" in kinds
    assert "capture" in kinds
    assert "capture-classified" in kinds
    for kind in ("capture-open", "capture", "capture-classified"):
        (at,) = _query(
            catalog,
            "SELECT at FROM events WHERE subject='cap' AND kind=? ORDER BY id DESC LIMIT 1",
            (kind,),
        )[0]
        assert at and at.endswith("Z")

    # FR-S9 summary: files / bytes / errors / novelty% / throughput present.
    out = r.output
    assert "files" in out and "bytes" in out
    assert "errors" in out
    assert "% novel" in out
    assert "MiB/s" in out
    assert "objects staged" in out


def test_destination_absent_degrades_to_index_only(
    tmp_path, cli_runner: CliRunner, fake_platform, monkeypatch
):
    src = _build_src(tmp_path)
    catalog = tmp_path / "catalog.sqlite"
    config = tmp_path / "diskarchiver.toml"
    # A destination path that does not exist ⇒ not reachable ⇒ index-only (FR-I5).
    missing_dest = tmp_path / "no-such-destination"
    config.write_text(
        f'catalog_path = "{catalog}"\n'
        f'destination = "{missing_dest}"\n\n'
        f"[pipeline]\nbatch_rows = 4\nbatch_seconds = 0.05\n"
    )
    _install_fake_platform(monkeypatch, fake_platform)
    cfg = ["--config", os.fspath(config)]
    _register_attach(cli_runner, cfg, src, "cap")

    r = cli_runner.invoke(main, [*cfg, "capture", "cap"])
    assert r.exit_code == 0, r.output

    # Zero CAS objects staged; a deferred-ingest notice was printed.
    staged = _query(catalog, "SELECT COUNT(*) FROM objects WHERE state='staged'")[0][0]
    assert staged == 0
    assert "deferred" in r.output.lower()
    assert "ingest --pending" in r.output

    # Disposition still resolved and status is held at 'classified' (never past it).
    (status,) = _query(catalog, "SELECT status FROM drives WHERE slug='cap'")[0]
    assert status == "classified"
    # No staging/objects tree was created under the (absent) destination.
    assert not (missing_dest / "staging" / "objects").exists()


def test_preflight_not_passed_also_degrades(
    tmp_path, cli_runner: CliRunner, fake_platform, monkeypatch, cas_dest
):
    src = _build_src(tmp_path)
    catalog = tmp_path / "catalog.sqlite"
    config = tmp_path / "diskarchiver.toml"
    config.write_text(
        f'catalog_path = "{catalog}"\n'
        f'destination = "{cas_dest}"\n\n'
        f"[pipeline]\nbatch_rows = 4\nbatch_seconds = 0.05\n"
    )
    _install_fake_platform(monkeypatch, fake_platform)
    cfg = ["--config", os.fspath(config)]
    _register_attach(cli_runner, cfg, src, "cap")
    # Destination exists but NO preflight verdict recorded ⇒ FR-I8 refuse ⇒ index-only.

    r = cli_runner.invoke(main, [*cfg, "capture", "cap"])
    assert r.exit_code == 0, r.output
    assert _query(catalog, "SELECT COUNT(*) FROM objects WHERE state='staged'")[0][0] == 0
    assert "deferred" in r.output.lower()


def test_midrun_destination_failure_leaves_generation_resumable(
    tmp_path, fake_platform, monkeypatch, cas_dest
):
    src = _build_src(tmp_path)
    catalog = tmp_path / "catalog.sqlite"
    config = tmp_path / "diskarchiver.toml"
    config.write_text(
        f'catalog_path = "{catalog}"\ndestination = "{cas_dest}"\n'
    )
    _install_fake_platform(monkeypatch, fake_platform)
    cfg = os.fspath(config)

    runner = CliRunner()
    reg = runner.invoke(main, ["--config", cfg, "register", os.fspath(src), "u", "--slug", "cap"])
    assert reg.exit_code == 0, reg.output
    att = runner.invoke(main, ["--config", cfg, "attach", os.fspath(src), "--confirm", "cap"])
    assert att.exit_code == 0, att.output
    _seed_preflight_pass(catalog, os.fspath(cas_dest))

    # Inject a destination write failure mid-capture.
    def _boom(*a, **k):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(capture_cmd.capture, "capture_drive", _boom)

    with pytest.raises(click.ClickException) as exc:
        capture_cmd.run(cfg, "cap")
    assert "resumable" in str(exc.value)
    assert "raw" not in str(exc.value)  # a clean message, not a traceback

    # The generation is left 'interrupted' (never stranded 'running'), and a
    # capture-interrupted event was audited (FR-R2).
    (gen_status,) = _query(catalog, "SELECT status FROM scans ORDER BY id DESC LIMIT 1")[0]
    assert gen_status == "interrupted"
    kinds = [row[0] for row in _query(catalog, "SELECT kind FROM events WHERE subject='cap'")]
    assert "capture-interrupted" in kinds
    # The drive did not advance to scanned/classified on a failed capture.
    (status,) = _query(catalog, "SELECT status FROM drives WHERE slug='cap'")[0]
    assert status == "registered"
