"""Per-file read-error capture without aborting the scan (FR-S4).

A single unreadable file must land a durable ``files.error`` row carrying its
errno while the scan continues over — and completes — the remaining readable
files. An isolated read error is NOT a health fault (that is the consecutive-error
threshold, Plan 01-04): the scan neither halts nor loses the good files.
"""

from __future__ import annotations

import os
import sqlite3

import blake3
import pytest

from diskarchiver.catalog.writer import CatalogWriter
from diskarchiver.scan import health, pipeline

pytestmark = pytest.mark.skipif(
    hasattr(os, "geteuid") and os.geteuid() == 0,
    reason="root bypasses filesystem permissions, so a chmod-000 file stays readable",
)


def _independent_digest(path: str) -> bytes:
    h = blake3.blake3()
    with open(path, "rb") as fh:
        h.update(fh.read())
    return h.digest()


def _seed_drive(conn: sqlite3.Connection) -> tuple[int, int]:
    now = "2026-07-06T00:00:00Z"
    device_id = conn.execute(
        "INSERT INTO devices (slug, physical_desc, created_at, updated_at) VALUES (?,?,?,?)",
        ("d01", "black WD usb", now, now),
    ).lastrowid
    drive_id = conn.execute(
        "INSERT INTO drives (device_id, slug, media_kind, created_at, updated_at) "
        "VALUES (?,?,?,?,?)",
        (device_id, "d01a", "flash", now, now),
    ).lastrowid
    scan_id = conn.execute(
        "INSERT INTO scans (drive_id, started_at, status, tool_version) VALUES (?,?,?,?)",
        (drive_id, now, "running", "0.1.0"),
    ).lastrowid
    conn.commit()
    return drive_id, scan_id


def test_unreadable_file_records_error_and_scan_completes(tmp_path, tmp_catalog, fake_platform):
    root = tmp_path / "src"
    root.mkdir()
    # Several readable files...
    for i in range(4):
        (root / f"ok_{i}.txt").write_bytes(f"readable content {i}\n".encode())
    # ...and one file made unreadable (chmod 000): open() for read raises EACCES.
    bad = root / "locked.bin"
    bad.write_bytes(b"you cannot read me\n")
    os.chmod(bad, 0o000)

    drive_id, scan_id = _seed_drive(tmp_catalog)
    writer = CatalogWriter(tmp_catalog, batch_rows=10, batch_seconds=0.1)
    writer.start()
    try:
        stats = pipeline.scan_drive(
            writer,
            drive_id=drive_id,
            scan_id=scan_id,
            root=os.fspath(root),
            platform=fake_platform,
            health_monitor=health.HealthMonitor("flash"),
        )
    finally:
        writer.close()
        os.chmod(bad, 0o644)  # restore so tmp cleanup can remove it

    # An isolated read error never halts the scan (FR-S4, not a health fault).
    assert stats.halted is False
    assert stats.errors == 1

    # The unreadable file has a durable error row carrying an errno; its hash is NULL.
    row = tmp_catalog.execute(
        "SELECT hash, error FROM files WHERE drive_id=? AND path='locked.bin'", (drive_id,)
    ).fetchone()
    assert row is not None
    stored_hash, stored_error = row
    assert stored_hash is None
    assert stored_error is not None
    assert "errno=" in stored_error

    # Every readable file was hashed correctly — the scan completed over them.
    (hashed,) = tmp_catalog.execute(
        "SELECT count(*) FROM files WHERE drive_id=? AND hash IS NOT NULL", (drive_id,)
    ).fetchone()
    assert hashed == 4
    sample = tmp_catalog.execute(
        "SELECT hash FROM files WHERE drive_id=? AND path='ok_0.txt'", (drive_id,)
    ).fetchone()
    assert sample[0] == _independent_digest(os.fspath(root / "ok_0.txt"))
