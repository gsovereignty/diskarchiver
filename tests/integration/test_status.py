"""``status`` fleet + per-drive dashboard tests (FR-R1, D-05/D-07/D-08).

Seeds a catalog with two drives — one healthy, one ``suspect`` carrying a read
error — and asserts:

* the fleet table shows both drives with an always-present HEALTH column (D-08),
* the suspect banner marker appears above the table (D-08),
* ``status --json`` parses and includes both drives with byte counts + health,
* ``status <slug>`` shows that one drive's last-scan summary + recent events and
  does NOT list the other drive (D-07).
"""

from __future__ import annotations

import json
import os

from diskarchiver.catalog import db, migrations
from diskarchiver.cli import main

NOW = "2026-07-06T00:00:00Z"


def _seed(catalog_path: str) -> None:
    """Two drives: 'healthy-usb' (ok, clean) and 'sick-usb' (suspect + read error)."""
    conn = db.connect(catalog_path)
    migrations.apply(conn)
    try:
        # ── healthy drive ────────────────────────────────────────────────────
        dev_h = conn.execute(
            "INSERT INTO devices (slug, physical_desc, health, created_at, updated_at) "
            "VALUES (?,?,?,?,?)",
            ("healthy-usb", "black WD 1TB", "ok", NOW, NOW),
        ).lastrowid
        drv_h = conn.execute(
            "INSERT INTO drives (device_id, slug, media_kind, status, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?)",
            (dev_h, "healthy-usb", "flash", "scanned", NOW, NOW),
        ).lastrowid
        scan_h = conn.execute(
            "INSERT INTO scans (drive_id, started_at, finished_at, status, files_seen, "
            "bytes_hashed, errors, tool_version) VALUES (?,?,?,?,?,?,?,?)",
            (drv_h, NOW, NOW, "complete", 2, 300, 0, "0.1.0"),
        ).lastrowid
        for name, size in (("a.txt", 100), ("b.txt", 200)):
            conn.execute(
                "INSERT INTO files (drive_id, first_scan_id, scan_id, path, size, hash) "
                "VALUES (?,?,?,?,?,?)",
                (drv_h, scan_h, scan_h, name, size, b"\x01" * 32),
            )
        conn.execute(
            "INSERT INTO events (at, actor, kind, subject, detail) VALUES (?,?,?,?,?)",
            (NOW, "diskarchiver", "scan", "healthy-usb", json.dumps({"scan_id": scan_h})),
        )

        # ── suspect drive with a read error (unwaived) ───────────────────────
        dev_s = conn.execute(
            "INSERT INTO devices (slug, physical_desc, health, created_at, updated_at) "
            "VALUES (?,?,?,?,?)",
            ("sick-usb", "grey Seagate 2TB", "suspect", NOW, NOW),
        ).lastrowid
        drv_s = conn.execute(
            "INSERT INTO drives (device_id, slug, media_kind, status, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?)",
            (dev_s, "sick-usb", "rotational", "registered", NOW, NOW),
        ).lastrowid
        scan_s = conn.execute(
            "INSERT INTO scans (drive_id, started_at, finished_at, status, files_seen, "
            "bytes_hashed, errors, tool_version) VALUES (?,?,?,?,?,?,?,?)",
            (drv_s, NOW, NOW, "halted-health", 1, 0, 1, "0.1.0"),
        ).lastrowid
        conn.execute(
            "INSERT INTO files (drive_id, first_scan_id, scan_id, path, size, hash, error) "
            "VALUES (?,?,?,?,?,?,?)",
            (drv_s, scan_s, scan_s, "bad.bin", 500, None, "errno=5: Input/output error"),
        )
        conn.execute(
            "INSERT INTO events (at, actor, kind, subject, detail) VALUES (?,?,?,?,?)",
            (NOW, "diskarchiver", "health-halt", "sick-usb", json.dumps({"scan_id": scan_s})),
        )
        conn.commit()
    finally:
        conn.close()


def _invoke(cli_runner, tmp_path, args):
    catalog_path = tmp_path / "catalog.sqlite"
    config_path = tmp_path / "diskarchiver.toml"
    config_path.write_text(f'catalog_path = "{catalog_path}"\n')
    if not catalog_path.exists():
        _seed(os.fspath(catalog_path))
    return cli_runner.invoke(main, ["--config", os.fspath(config_path), *args])


def test_fleet_table_shows_both_drives_with_health_column(cli_runner, tmp_path):
    r = _invoke(cli_runner, tmp_path, ["status"])
    assert r.exit_code == 0, r.output
    assert "HEALTH" in r.output  # always-shown health column (D-08)
    assert "healthy-usb" in r.output
    assert "sick-usb" in r.output
    # scanned byte count for the healthy drive is surfaced.
    assert "300" in r.output


def test_suspect_drive_triggers_top_banner(cli_runner, tmp_path):
    r = _invoke(cli_runner, tmp_path, ["status"])
    assert r.exit_code == 0, r.output
    from diskarchiver.commands.status import BANNER_MARKER

    assert BANNER_MARKER in r.output
    # The banner names the offending drive and appears above the table.
    assert "sick-usb" in r.output.split("\n", 1)[0]


def test_json_output_parses_with_both_drives(cli_runner, tmp_path):
    r = _invoke(cli_runner, tmp_path, ["status", "--json"])
    assert r.exit_code == 0, r.output
    payload = json.loads(r.output)  # must be valid machine-readable JSON
    assert payload["attention"] is True
    by_slug = {d["slug"]: d for d in payload["drives"]}
    assert set(by_slug) == {"healthy-usb", "sick-usb"}
    assert by_slug["healthy-usb"]["scanned_bytes"] == 300
    assert by_slug["healthy-usb"]["health"] == "ok"
    assert by_slug["sick-usb"]["health"] == "suspect"
    assert by_slug["sick-usb"]["errors"] == 1


def test_per_drive_view_shows_last_scan_and_events_only_for_one(cli_runner, tmp_path):
    r = _invoke(cli_runner, tmp_path, ["status", "sick-usb"])
    assert r.exit_code == 0, r.output
    assert "sick-usb" in r.output
    assert "healthy-usb" not in r.output  # does not list other drives (D-07)
    # last-scan summary present (files_seen / errors from the halted generation).
    assert "halted-health" in r.output
    assert "1 files seen" in r.output
    # recent events surfaced.
    assert "health-halt" in r.output


def test_per_drive_json_includes_last_scan_and_events(cli_runner, tmp_path):
    r = _invoke(cli_runner, tmp_path, ["status", "healthy-usb", "--json"])
    assert r.exit_code == 0, r.output
    view = json.loads(r.output)
    assert view["slug"] == "healthy-usb"
    assert view["last_scan"]["status"] == "complete"
    assert view["last_scan"]["files_seen"] == 2
    kinds = {e["kind"] for e in view["recent_events"]}
    assert "scan" in kinds
