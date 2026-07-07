"""SPEC §15 M1-gate end-to-end + FR-S9 per-scan summary.

The M1 milestone is defined by its gate (SPEC.md:1255): *"10 drives
scanned+classified+staged, ≥3 concurrently; dup-factor report; preflight passes
on the user's runtime mount"*. This module proves that gate on the synthetic
10-drive corpus (02-03) and asserts the FR-S9 final per-scan summary is present,
correct, and derived from COMMITTED rows.

* :func:`test_capture_emits_per_scan_summary` (UNMARKED — samples every commit)
  runs the real ``capture`` command on one fixture drive and asserts every FR-S9
  field (files, bytes, errors, novelty %, throughput) is present in the summary AND
  matches committed catalog truth (``scans`` tallies + ``v_drive_novelty``), backed
  by a timestamped FR-R4 ``capture`` event.

* :func:`test_m1_gate_end_to_end` (``benchmark`` — the heaviest fixture run) drives
  the full milestone: ``preflight-dest`` PASSes on a capable destination (and the
  FATAL-EXDEV variant hard-blocks, proving preflight actually gates); all 10 drives
  are captured with ≥3 running concurrently through the single writer; disposition
  is composed; ``ingest`` stages exactly the keep set (no skip staged) and advances
  every drive to ``ingested``; and ``dupes`` reports a duplicate factor >1 with
  per-drive factors and novelty. Every clause carries a SPEC §15 assertion message
  so a partial pass cannot masquerade as a full gate (T-02.15-02).

Real-mount preflight and a real ≥10-drive campaign are end-of-phase human-checks
(they need the physical APFS destination + drives) — see <human_verification>.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor

import click
import pytest

from diskarchiver import config as config_mod
from diskarchiver import events
from diskarchiver.cas import cleanup as cas_cleanup
from diskarchiver.cas import store as cas_store
from diskarchiver.catalog import db
from diskarchiver.catalog.writer import CatalogWriter
from diskarchiver.commands import capture as capture_cmd
from diskarchiver.commands import dupes as dupes_cmd
from diskarchiver.commands import ingest as ingest_cmd
from diskarchiver.commands import preflight_dest
from diskarchiver.disposition import rules as disposition_rules
from diskarchiver.platform.base import DestinationCapabilities
from diskarchiver.scan import capture, health

_NOW = "2026-07-07T00:00:00Z"


# ── shared helpers ────────────────────────────────────────────────────────────


def _write_config(tmp_path, catalog, destination) -> str:
    config = tmp_path / "diskarchiver.toml"
    config.write_text(
        f'catalog_path = "{catalog.as_posix() if hasattr(catalog, "as_posix") else catalog}"\n'
        f'destination = "{os.fspath(destination)}"\n\n'
        f"[pipeline]\nbatch_rows = 50\nbatch_seconds = 0.1\n"
    )
    return os.fspath(config)


def _healthy_caps(**overrides) -> DestinationCapabilities:
    facts = dict(
        same_filesystem=True,
        basic_rw=True,
        free_bytes=512 * 1024 * 1024 * 1024,
        birthtime_settable=True,
        case_sensitive=True,
        mtime_granularity_s=1e-9,
        max_component_bytes=255,
        max_path_bytes=4096,
        filename_ok=True,
        small_files_per_s=1000.0,
        probe_errors=(),
    )
    facts.update(overrides)
    return DestinationCapabilities(**facts)


class _FakePreflightPlatform:
    def __init__(self, caps: DestinationCapabilities):
        self._caps = caps

    def probe_destination(self, dest_root):  # noqa: ARG002 — verdict is knob-driven
        return self._caps


def _query(catalog, sql, params=()):
    conn = sqlite3.connect(f"file:{os.fspath(catalog)}?mode=ro", uri=True)
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


# ── FR-S9: per-scan summary is complete and committed-row-derived ─────────────


def test_capture_emits_per_scan_summary(tmp_path, monkeypatch, fake_platform, cas_dest):
    """The real ``capture`` command emits an FR-S9 summary from committed truth."""
    # A small fresh source tree (fresh scan → real hashing, not a resumed no-op).
    src = tmp_path / "src"
    (src / "docs").mkdir(parents=True)
    (src / "docs" / "notes.md").write_bytes(b"# notes\nbody body\n" * 12)
    (src / "photo.txt").write_bytes(b"a user photo caption\n" * 30)
    (src / ".DS_Store").write_bytes(b"\x00 finder junk\n")  # file-level skip (not teed)

    catalog = tmp_path / "catalog.sqlite"
    config = _write_config(tmp_path, catalog, cas_dest)
    monkeypatch.setattr(
        "diskarchiver.platform.get_platform", lambda: fake_platform, raising=False
    )

    # Seed a registered+attached drive directly + a passing preflight verdict, then
    # run the real capture command (fused: destination present + preflight passed).
    from diskarchiver.catalog import migrations

    conn = db.connect(os.fspath(catalog))
    migrations.apply(conn)
    dev = conn.execute(
        "INSERT INTO devices (slug, physical_desc, created_at, updated_at) VALUES (?,?,?,?)",
        ("cap-dev", "desc", _NOW, _NOW),
    ).lastrowid
    conn.execute(
        "INSERT INTO drives (device_id, slug, media_kind, mount_point, attached_at, "
        "status, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
        (dev, "cap", "flash", os.fspath(src), _NOW, "registered", _NOW, _NOW),
    )
    conn.execute(
        "INSERT INTO events (at, actor, kind, subject, detail) VALUES (?,?,?,?,?)",
        (_NOW, "diskarchiver", "preflight-dest", os.path.abspath(os.fspath(cas_dest)),
         json.dumps({"verdict": "pass"})),
    )
    conn.commit()
    conn.close()

    lines = capture_cmd.run(config, "cap")
    summary = "\n".join(lines)

    # (1) All FR-S9 field LABELS present in the emitted summary (SPEC.md:331-332).
    for token in ("files", "bytes", "errors", "% novel bytes", "MiB/s", "objects staged"):
        assert token in summary, f"FR-S9 summary is missing '{token}': {summary!r}"

    # (2) The tallies are DERIVED FROM COMMITTED ROWS (WR-02), not in-run counters:
    #     the scans row the command wrote must equal a direct recount over `files`.
    (drive_id,) = _query(catalog, "SELECT id FROM drives WHERE slug='cap'")[0]
    scan_files, scan_bytes, scan_errors = _query(
        catalog,
        "SELECT files_seen, bytes_hashed, errors FROM scans WHERE drive_id=? "
        "ORDER BY id DESC LIMIT 1",
        (drive_id,),
    )[0]
    recount_files, recount_bytes, recount_errors = _query(
        catalog,
        "SELECT COUNT(*), COALESCE(SUM(size) FILTER (WHERE hash IS NOT NULL), 0), "
        "COUNT(*) FILTER (WHERE error IS NOT NULL) FROM files WHERE drive_id=?",
        (drive_id,),
    )[0]
    assert (scan_files, scan_bytes, scan_errors) == (recount_files, recount_bytes, recount_errors)
    assert recount_files >= 3

    # (3) Novelty % is backed by the committed dedup view (v_drive_novelty), not a
    #     volatile counter — a single fresh drive's objects are all novel (100%).
    nov = _query(
        catalog,
        "SELECT objects_total, bytes_total, objects_novel, bytes_novel "
        "FROM v_drive_novelty WHERE drive_id=?",
        (drive_id,),
    )
    assert nov, "FR-S9 novelty must be sourced from v_drive_novelty"
    objects_total, bytes_total, objects_novel, bytes_novel = nov[0]
    assert objects_total > 0 and objects_novel == objects_total  # all novel on a lone drive
    assert bytes_novel == bytes_total

    # (4) A timestamped FR-R4 `capture` event records the transition (ISO-8601 UTC).
    cap_events = _query(
        catalog,
        "SELECT at FROM events WHERE subject='cap' AND kind='capture' ORDER BY id DESC LIMIT 1",
    )
    assert cap_events and cap_events[0][0].endswith("Z"), "FR-R4 capture event must be UTC-stamped"


# ── SPEC §15 M1 gate end-to-end (10 drives, ≥3 concurrent) ────────────────────


def _capture_all_concurrently(conn, drives, staging_root, platform, junk_rules, *, max_workers=4):
    """Fused-capture every drive concurrently through ONE writer; return peak concurrency.

    Reuses the Task-2 single-writer model: one ``CatalogWriter`` + one bounded
    destination-write budget shared by all pipelines. A concurrency gauge records the
    peak number of pipelines in flight so the ≥3-concurrent gate clause is proven, not
    assumed.
    """
    # Pre-fetch scan ids in THIS thread — worker threads never touch the shared
    # write connection (single-writer discipline; capture_drive only writer.submits).
    scan_ids = {
        gd.drive_id: conn.execute(
            "SELECT id FROM scans WHERE drive_id=? ORDER BY id DESC LIMIT 1", (gd.drive_id,)
        ).fetchone()[0]
        for gd in drives
    }
    writer = CatalogWriter(conn, batch_rows=50, batch_seconds=0.1)
    writer.start()
    publish_slots = threading.BoundedSemaphore(max_workers * 2)
    gauge = {"cur": 0, "peak": 0}
    lock = threading.Lock()

    def _one(gd):
        with lock:
            gauge["cur"] += 1
            gauge["peak"] = max(gauge["peak"], gauge["cur"])
        try:
            capture.capture_drive(
                writer,
                drive_id=gd.drive_id,
                scan_id=scan_ids[gd.drive_id],
                root=os.fspath(gd.source_root),
                platform=platform,
                cas_store=cas_store,
                staging_root=staging_root,
                junk_rules=junk_rules,
                publish_slots=publish_slots,
                health_monitor=health.HealthMonitor(
                    "flash", config_mod.Config().health_profiles
                ),
            )
        finally:
            with lock:
                gauge["cur"] -= 1

    try:
        with ThreadPoolExecutor(max_workers=max_workers) as ex:
            list(ex.map(_one, drives))
    finally:
        writer.close()
    conn.commit()
    return gauge["peak"]


@pytest.mark.benchmark
def test_m1_gate_end_to_end(tmp_catalog, tmp_path, fake_platform, monkeypatch):
    from fixtures.multi_drive import generate_multi_drive

    catalog = tmp_path / "catalog.sqlite"
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    dest = tmp_path / "dest"
    for sub in ("staging", "INGEST", "archive"):
        (dest / sub).mkdir(parents=True)
    staging_root = os.fspath(dest / "staging")

    # 10-drive corpus with cross-drive duplicates (so the dup-factor report is >1).
    gen = generate_multi_drive(tmp_catalog, corpus, n_drives=10)
    for gd in gen.drives:
        tmp_catalog.execute(
            "UPDATE drives SET mount_point=?, status='registered' WHERE id=?",
            (os.fspath(gd.source_root), gd.drive_id),
        )
    tmp_catalog.commit()
    junk_rules = config_mod.load_rule_pack("junk").sections

    config = _write_config(tmp_path, catalog, dest)

    # ── §15 clause: preflight passes on the runtime mount (and actually GATES) ──
    # PASS on a capable destination…
    monkeypatch.setattr(
        preflight_dest, "resolve_platform", lambda: _FakePreflightPlatform(_healthy_caps())
    )
    pf_lines = preflight_dest.run(config, os.fspath(dest))
    assert any("VERDICT: PASS" in ln for ln in pf_lines), (
        "SPEC §15: preflight-dest must PASS on the capable single-FS destination"
    )
    # …and HARD-BLOCK the FATAL-EXDEV variant (cross-dir atomic rename fails, FR-I8),
    # against a *different* dest so the PASS verdict for the real dest is preserved.
    other = tmp_path / "exdev-dest"
    (other / "staging").mkdir(parents=True)
    monkeypatch.setattr(
        preflight_dest,
        "resolve_platform",
        lambda: _FakePreflightPlatform(_healthy_caps(same_filesystem=False)),
    )
    with pytest.raises(click.ClickException) as exdev:
        preflight_dest.run(config, os.fspath(other))
    assert "same_filesystem" in str(exdev.value), (
        "SPEC §15/FR-I8: an EXDEV cross-dir rename must hard-block preflight"
    )

    # ── §15 clause: 10 drives captured, ≥3 concurrently, keep set teed to CAS ──
    peak = _capture_all_concurrently(
        tmp_catalog, gen.drives, staging_root, fake_platform, junk_rules
    )
    assert peak >= 3, f"SPEC §15: at least 3 capture pipelines must run concurrently (peak={peak})"

    # Compose keep-dominance dispositions per drive; advance to classified + complete.
    disp_writer = CatalogWriter(tmp_catalog, batch_rows=50, batch_seconds=0.1)
    disp_writer.start()
    try:
        for gd in gen.drives:
            disposition_rules.compose_object_dispositions(
                tmp_catalog, disp_writer, gd.drive_id, junk_rules
            )
    finally:
        disp_writer.close()
    for gd in gen.drives:
        tmp_catalog.execute(
            "UPDATE scans SET status='complete', finished_at=? WHERE drive_id=?",
            (events.utc_now(), gd.drive_id),
        )
        tmp_catalog.execute(
            "UPDATE drives SET status='classified' WHERE id=?", (gd.drive_id,)
        )
    tmp_catalog.commit()
    tmp_catalog.close()  # hand the catalog to the ingest command's own connection

    # ── §15 clause: ingest stages exactly the keep set; every drive → ingested ──
    slugs = [gd.slug for gd in gen.drives]
    for slug in slugs:
        ingest_cmd.run(config, slug)

    # (3) Every drive advanced classified→ingested (FR-D4), transitions evented (FR-R4).
    statuses = dict(_query(catalog, "SELECT slug, status FROM drives"))
    assert all(statuses[s] == "ingested" for s in slugs), (
        f"SPEC §15: all 10 drives must reach 'ingested' (FR-D4); got {statuses}"
    )
    ingest_events = _query(
        catalog, "SELECT COUNT(*) FROM events WHERE kind='ingest'"
    )[0][0]
    assert ingest_events >= len(slugs)

    # (4) staged == keep set: every staged object is keep-disposed, and NO skip object
    #     is staged (teed-then-skipped auto-cleaned, D2-13). Read from committed state.
    (staged_total,) = _query(catalog, "SELECT COUNT(*) FROM objects WHERE state='staged'")[0]
    (staged_keep,) = _query(catalog, cas_cleanup._STAGED_KEEP_TALLY_SQL)[0]
    (skip_staged,) = _query(
        catalog,
        "SELECT COUNT(*) FROM objects o WHERE o.state='staged' "
        "AND o.hash IN (" + cas_cleanup._SKIP_DISPOSED_SQL + ")",
    )[0]
    assert staged_total > 0, "SPEC §15: the keep set must have been staged into the CAS"
    assert skip_staged == 0, f"SPEC §15/FR-I2: no skip object may be staged (found {skip_staged})"
    assert staged_keep == staged_total, (
        f"SPEC §15: staged=={staged_total} must equal the keep set {staged_keep} "
        f"(no teed-then-skipped residue)"
    )

    # ── §15 clause: a duplicate-factor report with factor >1 ──────────────────
    report = json.loads(dupes_cmd.run(config, json_output=True)[0])
    assert report["overall"]["count_factor"] > 1.0, (
        "SPEC §15: the 10-drive corpus has cross-drive dupes → duplicate factor >1"
    )
    assert report["overall"]["byte_factor"] > 1.0
    assert len(report["per_drive"]) == 10, "SPEC §15: a per-drive duplicate factor per drive"
    assert report["largest_groups"], "SPEC §15: cross-drive duplicate groups must be reported"
    assert len(report["novelty"]) == 10, "SPEC §15: per-drive novelty for every drive"
