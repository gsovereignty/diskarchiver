"""Fault-injection integration tests for the drive-health slice (FR-D5).

Exercises the always-available read-error/latency monitor end to end:

  * a synthetic read-error storm HALTS the faulting drive, flags its device
    ``suspect``, writes a ``scans.status = 'halted-health'`` row, and audits a
    ``health-halt`` event;
  * a concurrent healthy synthetic drive completes normally — one bad drive never
    stalls another (D-12);
  * ``attach --accept-risk`` records a session-scoped waiver event and a
    subsequent scan proceeds past the injected fault (D-10);
  * SMART ``prefail`` at attach gates scanning until ``--accept-risk`` (FR-D5).

The storm is injected via a synthetic reader (``hash_fn`` / a monkeypatched
``hasher.hash_file`` that raises ``OSError``) rather than real latency, so the
test is deterministic and fast.
"""

from __future__ import annotations

import errno
import os
import sqlite3
import threading
import types

from diskarchiver.catalog.writer import CatalogWriter
from diskarchiver.cli import main
from diskarchiver.scan import hasher, health, pipeline


def _cfg(tmp_path):
    catalog = tmp_path / "catalog.sqlite"
    config = tmp_path / "diskarchiver.toml"
    config.write_text(f'catalog_path = "{catalog}"\n')
    return catalog, config


def _install(monkeypatch, platform):
    monkeypatch.setattr(
        "diskarchiver.platform.get_platform", lambda: platform, raising=False
    )


def _fault_tree(tmp_path):
    """A source tree with enough regular files to exceed the consecutive-error halt."""
    root = tmp_path / "src"
    root.mkdir()
    for i in range(8):
        (root / f"f{i:02d}.bin").write_bytes(b"payload\n")
    return root


def _boom(path, size, cutoff):
    raise OSError(errno.EIO, "injected read error")


def _query(catalog, sql, params=()):
    conn = sqlite3.connect(os.fspath(catalog))
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


# ── the faulting drive halts + is flagged suspect + audited ─────────────────────
def test_read_error_storm_halts_drive_and_flags_suspect(
    tmp_path, cli_runner, fake_platform, monkeypatch
):
    _install(monkeypatch, fake_platform)
    catalog, config = _cfg(tmp_path)
    src = os.fspath(_fault_tree(tmp_path))

    assert cli_runner.invoke(
        main, ["--config", os.fspath(config), "register", src, "failing drive", "--slug", "bad"]
    ).exit_code == 0
    assert cli_runner.invoke(
        main, ["--config", os.fspath(config), "attach", src, "--confirm", "bad"]
    ).exit_code == 0

    # Inject a read-error storm for every file read.
    monkeypatch.setattr("diskarchiver.scan.hasher.hash_file", _boom)

    r = cli_runner.invoke(main, ["--config", os.fspath(config), "scan", "bad"])
    assert r.exit_code == 0, r.output
    assert "HALTED" in r.output

    # The scan generation is recorded halted-health.
    (status,) = _query(catalog, "SELECT status FROM scans ORDER BY id DESC LIMIT 1")[0]
    assert status == "halted-health"
    # The physical device is flagged suspect.
    (dev_health,) = _query(catalog, "SELECT health FROM devices WHERE slug='bad'")[0]
    assert dev_health == "suspect"
    # The drive did NOT advance to 'scanned'.
    (drv_status,) = _query(catalog, "SELECT status FROM drives WHERE slug='bad'")[0]
    assert drv_status != "scanned"
    # The halt is audited.
    assert _query(catalog, "SELECT 1 FROM events WHERE kind='health-halt' AND subject='bad'")


# ── one bad drive never stalls a concurrent healthy drive (D-12) ────────────────
def test_concurrent_healthy_drive_unaffected_by_a_faulting_drive(
    tmp_catalog, synthetic_tree, fake_platform
):
    now = "2026-07-06T00:00:00Z"

    def _seed(slug):
        device_id = tmp_catalog.execute(
            "INSERT INTO devices (slug, physical_desc, created_at, updated_at) VALUES (?,?,?,?)",
            (slug, f"desc {slug}", now, now),
        ).lastrowid
        drive_id = tmp_catalog.execute(
            "INSERT INTO drives (device_id, slug, media_kind, created_at, updated_at) "
            "VALUES (?,?,?,?,?)",
            (device_id, f"{slug}a", "flash", now, now),
        ).lastrowid
        scan_id = tmp_catalog.execute(
            "INSERT INTO scans (drive_id, started_at, status, tool_version) VALUES (?,?,?,?)",
            (drive_id, now, "running", "0.1.0"),
        ).lastrowid
        return drive_id, scan_id

    bad_drive, bad_scan = _seed("bad")
    ok_drive, ok_scan = _seed("ok")
    tmp_catalog.commit()

    writer = CatalogWriter(tmp_catalog, batch_rows=5, batch_seconds=0.05)
    writer.start()
    results: dict[str, pipeline.ScanStats] = {}

    def _run(name, drive_id, scan_id, hash_fn):
        results[name] = pipeline.scan_drive(
            writer,
            drive_id=drive_id,
            scan_id=scan_id,
            root=os.fspath(synthetic_tree),
            platform=fake_platform,
            health_monitor=health.HealthMonitor("flash"),
            hash_fn=hash_fn,
        )

    threads = [
        threading.Thread(target=_run, args=("bad", bad_drive, bad_scan, _boom)),
        threading.Thread(target=_run, args=("ok", ok_drive, ok_scan, hasher.hash_file)),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    writer.close()

    # The faulting drive halted; the healthy drive completed uninterrupted (D-12).
    assert results["bad"].halted is True
    assert results["ok"].halted is False

    (ok_hashed,) = tmp_catalog.execute(
        "SELECT count(*) FROM files WHERE drive_id=? AND hash IS NOT NULL", (ok_drive,)
    ).fetchone()
    assert ok_hashed >= 1


# ── --accept-risk waiver: audited + scan proceeds past the fault (D-10) ─────────
def test_accept_risk_waiver_resumes_past_injected_fault(
    tmp_path, cli_runner, fake_platform, monkeypatch
):
    _install(monkeypatch, fake_platform)
    catalog, config = _cfg(tmp_path)
    src = os.fspath(_fault_tree(tmp_path))

    assert cli_runner.invoke(
        main, ["--config", os.fspath(config), "register", src, "risky drive", "--slug", "risky"]
    ).exit_code == 0
    # Attach with a session-scoped waiver.
    ra = cli_runner.invoke(
        main, ["--config", os.fspath(config), "attach", src, "--confirm", "risky", "--accept-risk"]
    )
    assert ra.exit_code == 0, ra.output
    # The waiver is event-logged (D-10).
    assert _query(catalog, "SELECT 1 FROM events WHERE kind='accept-risk' AND subject='risky'")

    # Same read-error storm as before — but the waiver suppresses the halt.
    monkeypatch.setattr("diskarchiver.scan.hasher.hash_file", _boom)
    r = cli_runner.invoke(main, ["--config", os.fspath(config), "scan", "risky"])
    assert r.exit_code == 0, r.output
    assert "HALTED" not in r.output

    # The scan proceeded to completion despite the fault.
    (status,) = _query(catalog, "SELECT status FROM scans ORDER BY id DESC LIMIT 1")[0]
    assert status == "complete"


# ── SMART prefail at attach gates scanning until --accept-risk (FR-D5) ──────────
def test_smart_prefail_gates_scan_until_accept_risk(
    tmp_path, cli_runner, fake_platform, monkeypatch
):
    # A platform whose SMART reports prefail (a failing drive).
    prefail_platform = types.SimpleNamespace(
        volume_identity=fake_platform.volume_identity,
        mount_source_readonly=fake_platform.mount_source_readonly,
        read_birthtime=fake_platform.read_birthtime,
        resolve_device_node=fake_platform.resolve_device_node,
        query_smart=lambda device: types.SimpleNamespace(
            status=health.SMART_PREFAIL, device_type="sat"
        ),
    )
    _install(monkeypatch, prefail_platform)
    catalog, config = _cfg(tmp_path)
    src = os.fspath(_fault_tree(tmp_path))

    assert cli_runner.invoke(
        main, ["--config", os.fspath(config), "register", src, "prefail drive", "--slug", "pf"]
    ).exit_code == 0

    # Attach WITHOUT a waiver: prefail warns prominently and flags the device.
    ra = cli_runner.invoke(
        main, ["--config", os.fspath(config), "attach", src, "--confirm", "pf"]
    )
    assert ra.exit_code == 0, ra.output
    assert "PREFAIL" in ra.output.upper()
    (dev_health,) = _query(catalog, "SELECT health FROM devices WHERE slug='pf'")[0]
    assert dev_health == "suspect"

    # Scan is BLOCKED without --accept-risk.
    blocked = cli_runner.invoke(main, ["--config", os.fspath(config), "scan", "pf"])
    assert blocked.exit_code != 0
    assert "prefail" in blocked.output.lower() or "blocked" in blocked.output.lower()

    # Re-attach WITH the waiver ungates scanning.
    assert cli_runner.invoke(
        main, ["--config", os.fspath(config), "attach", src, "--confirm", "pf", "--accept-risk"]
    ).exit_code == 0
    ok = cli_runner.invoke(main, ["--config", os.fspath(config), "scan", "pf"])
    assert ok.exit_code == 0, ok.output
