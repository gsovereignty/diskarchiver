"""Unit tests for the WAL SQLite catalog (schema, writer, migrations, config).

Covers the M0 catalog contract: the §10 subset of tables plus the M0 additive
binding + free-space columns, one-row-per-(drive, path) upsert idempotency,
NULL M1+ columns, the single batched writer thread, and config defaults.
"""

from __future__ import annotations

import sqlite3
import time

import pytest

from diskarchiver import config as config_mod
from diskarchiver import events
from diskarchiver.catalog import db, migrations
from diskarchiver.catalog.writer import CatalogWriter

M0_TABLES = {"devices", "drives", "scans", "files", "events", "files_history"}


def _seed_drive(conn: sqlite3.Connection) -> tuple[int, int]:
    """Insert a device + drive + scan, returning (drive_id, scan_id)."""
    now = "2026-07-06T00:00:00Z"
    cur = conn.execute(
        "INSERT INTO devices (slug, physical_desc, created_at, updated_at) VALUES (?,?,?,?)",
        ("d01", "black WD usb", now, now),
    )
    device_id = cur.lastrowid
    cur = conn.execute(
        "INSERT INTO drives (device_id, slug, media_kind, mount_point, attached_at, "
        "free_bytes, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
        (device_id, "d01a", "flash", "/Volumes/TEST", now, 1234, now, now),
    )
    drive_id = cur.lastrowid
    cur = conn.execute(
        "INSERT INTO scans (drive_id, started_at, status, tool_version) VALUES (?,?,?,?)",
        (drive_id, now, "running", "0.1.0"),
    )
    scan_id = cur.lastrowid
    conn.commit()
    return drive_id, scan_id


def test_fresh_catalog_creates_m0_tables_and_user_version(tmp_catalog):
    names = {
        r[0]
        for r in tmp_catalog.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    assert M0_TABLES <= names
    (version,) = tmp_catalog.execute("PRAGMA user_version").fetchone()
    assert version == migrations.SCHEMA_VERSION
    assert version >= 1


def test_journal_mode_is_wal(tmp_catalog):
    (mode,) = tmp_catalog.execute("PRAGMA journal_mode").fetchone()
    assert mode.lower() == "wal"


def test_drives_has_binding_and_free_space_columns(tmp_catalog):
    cols = {r[1] for r in tmp_catalog.execute("PRAGMA table_info(drives)").fetchall()}
    assert {"mount_point", "attached_at", "free_bytes"} <= cols


def test_upsert_same_drive_path_yields_one_row(tmp_catalog):
    drive_id, scan_id = _seed_drive(tmp_catalog)
    for hexdigest in (b"\x01" * 32, b"\x02" * 32):
        tmp_catalog.execute(
            "INSERT INTO files (drive_id, first_scan_id, scan_id, path, size, hash) "
            "VALUES (?,?,?,?,?,?) "
            "ON CONFLICT(drive_id, path) DO UPDATE SET "
            "scan_id=excluded.scan_id, size=excluded.size, hash=excluded.hash",
            (drive_id, scan_id, scan_id, "docs/a.txt", 10, hexdigest),
        )
    tmp_catalog.commit()
    (count,) = tmp_catalog.execute(
        "SELECT count(*) FROM files WHERE drive_id=? AND path=?",
        (drive_id, "docs/a.txt"),
    ).fetchone()
    assert count == 1
    (stored,) = tmp_catalog.execute(
        "SELECT hash FROM files WHERE drive_id=? AND path=?", (drive_id, "docs/a.txt")
    ).fetchone()
    assert stored == b"\x02" * 32


def test_files_row_with_m1_columns_null(tmp_catalog):
    drive_id, scan_id = _seed_drive(tmp_catalog)
    tmp_catalog.execute(
        "INSERT INTO files (drive_id, first_scan_id, scan_id, path, size, hash, "
        "tree_instance_id, companion_group, bundle_root, missing_since_scan_id) "
        "VALUES (?,?,?,?,?,?,NULL,NULL,NULL,NULL)",
        (drive_id, scan_id, scan_id, "b.bin", 5, b"\x03" * 32),
    )
    tmp_catalog.commit()
    row = tmp_catalog.execute(
        "SELECT tree_instance_id, companion_group, bundle_root, missing_since_scan_id "
        "FROM files WHERE path=?",
        ("b.bin",),
    ).fetchone()
    assert row == (None, None, None, None)


def test_events_emit_inserts_row_with_iso_utc(tmp_catalog):
    events.emit(tmp_catalog, kind="attach", subject="d01a", detail={"ok": True})
    tmp_catalog.commit()
    row = tmp_catalog.execute("SELECT at, kind, subject FROM events").fetchone()
    assert row is not None
    at, kind, subject = row
    assert kind == "attach" and subject == "d01a"
    assert at.endswith("Z") and "T" in at


def test_writer_flushes_batch_by_count(tmp_path):
    catalog_path = tmp_path / "catalog.sqlite"
    conn = db.connect(str(catalog_path))
    migrations.apply(conn)
    conn.execute("CREATE TABLE scratch (x INTEGER)")
    conn.commit()

    writer = CatalogWriter(conn, batch_rows=500, batch_seconds=60.0)
    writer.start()
    writer.submit("INSERT INTO scratch (x) VALUES (?)", [(i,) for i in range(500)])
    writer.close()  # drains + flushes remaining

    ro = sqlite3.connect(str(catalog_path))
    (count,) = ro.execute("SELECT count(*) FROM scratch").fetchone()
    ro.close()
    conn.close()
    assert count == 500


def test_writer_flushes_batch_by_time(tmp_path):
    catalog_path = tmp_path / "catalog.sqlite"
    conn = db.connect(str(catalog_path))
    migrations.apply(conn)
    conn.execute("CREATE TABLE scratch (x INTEGER)")
    conn.commit()

    writer = CatalogWriter(conn, batch_rows=500, batch_seconds=0.2)
    writer.start()
    writer.submit("INSERT INTO scratch (x) VALUES (?)", [(1,), (2,), (3,)])
    time.sleep(0.6)  # exceed the time-based flush window

    ro = sqlite3.connect(str(catalog_path))
    (count,) = ro.execute("SELECT count(*) FROM scratch").fetchone()
    ro.close()
    writer.close()
    conn.close()
    assert count == 3


def test_migration_refuses_catalog_newer_than_tool(tmp_path):
    catalog_path = tmp_path / "catalog.sqlite"
    conn = db.connect(str(catalog_path))
    conn.execute(f"PRAGMA user_version={migrations.SCHEMA_VERSION + 5}")
    conn.commit()
    with pytest.raises(migrations.CatalogTooNewError):
        migrations.apply(conn)
    conn.close()


def test_config_defaults_with_no_file():
    cfg = config_mod.load()
    assert cfg.catalog_path
    assert "default" in cfg.health_profiles
    assert "optical" in cfg.health_profiles
    # pipeline params present with researched defaults
    assert cfg.pipeline["batch_rows"] == 500
    assert cfg.pipeline["batch_seconds"] == 5.0


def test_config_override_from_file(tmp_path):
    cfg_file = tmp_path / "diskarchiver.toml"
    cfg_file.write_text('catalog_path = "/tmp/custom.sqlite"\n')
    cfg = config_mod.load(str(cfg_file))
    assert cfg.catalog_path == "/tmp/custom.sqlite"
    # defaults still present for unspecified sections
    assert "optical" in cfg.health_profiles
