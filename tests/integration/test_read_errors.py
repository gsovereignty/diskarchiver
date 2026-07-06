"""Per-file read-error capture without aborting the scan (FR-S4).

A single unreadable file must land a durable ``files.error`` row carrying its
errno while the scan continues over — and completes — the remaining readable
files. An isolated read error is NOT a health fault (that is the consecutive-error
threshold, Plan 01-04): the scan neither halts nor loses the good files.
"""

from __future__ import annotations

import errno
import os
import sqlite3

import blake3
import pytest

from diskarchiver.catalog.writer import CatalogWriter
from diskarchiver.scan import health, pipeline
from diskarchiver.scan import walk as walk_mod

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


def test_stat_time_error_records_error_and_siblings_still_walked(
    tmp_path, tmp_catalog, fake_platform, monkeypatch
):
    """GAP #1 / T-08-01: a metadata-read (stat) failure on the alphabetically-FIRST
    entry must record a durable files.error row and NEVER abort the walk — both
    healthy siblings are still walked and hashed, and the poison path becomes a
    resume skip member so the drive never re-aborts (FR-S4/FR-S1/NFR-2/G1).
    """
    root = tmp_path / "src"
    root.mkdir()
    # Names chosen so the failing entry sorts FIRST in byte-lex order — if the walk
    # aborted on it, the two later siblings would never be reached.
    poison = root / "a_poison.bin"
    poison.write_bytes(b"cannot stat me\n")
    ok1 = root / "b_ok.txt"
    ok1.write_bytes(b"healthy sibling one\n")
    ok2 = root / "c_ok.txt"
    ok2.write_bytes(b"healthy sibling two\n")

    # os.DirEntry.stat cannot be monkeypatched directly, so wrap os.scandir (as used
    # by the walk) to swap the poison dirent for a stub whose .stat() raises OSError
    # while it still reports as a regular file. The real siblings pass through.
    real_scandir = os.scandir

    class _StatFailingDirEntry:
        name = "a_poison.bin"
        path = os.fspath(poison)

        def is_symlink(self):
            return False

        def is_dir(self, *, follow_symlinks=True):
            return False

        def is_file(self, *, follow_symlinks=True):
            return True

        def stat(self, *, follow_symlinks=True):
            raise OSError(errno.EIO, os.strerror(errno.EIO), self.path)

    class _FakeScandir:
        def __init__(self, entries):
            self._entries = entries

        def __enter__(self):
            return iter(self._entries)

        def __exit__(self, *exc):
            return False

    def fake_scandir(path):
        with real_scandir(path) as it:
            entries = [e for e in it if e.name != "a_poison.bin"]
        entries.append(_StatFailingDirEntry())
        return _FakeScandir(entries)

    monkeypatch.setattr(walk_mod.os, "scandir", fake_scandir)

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

    # (a) The call RETURNED (no exception escaped) and the failure is not a halt.
    assert stats.halted is False
    assert stats.errors == 1

    # (b) The poison path has a durable error row carrying an errno; its hash is NULL.
    row = tmp_catalog.execute(
        "SELECT hash, error FROM files WHERE drive_id=? AND path='a_poison.bin'",
        (drive_id,),
    ).fetchone()
    assert row is not None
    stored_hash, stored_error = row
    assert stored_hash is None
    assert stored_error is not None
    assert "errno=" in stored_error

    # (c) BOTH healthy siblings were still walked and hashed correctly.
    for name in ("b_ok.txt", "c_ok.txt"):
        r = tmp_catalog.execute(
            "SELECT hash FROM files WHERE drive_id=? AND path=?", (drive_id, name)
        ).fetchone()
        assert r is not None
        assert r[0] is not None
        assert r[0] == _independent_digest(os.fspath(root / name))

    # (d) The poison path is a resume skip member (existing predicate
    # `hash IS NOT NULL OR error IS NOT NULL`), so a resumed scan never re-aborts.
    (finished_poison,) = tmp_catalog.execute(
        "SELECT count(*) FROM files WHERE drive_id=? AND path='a_poison.bin' "
        "AND (hash IS NOT NULL OR error IS NOT NULL)",
        (drive_id,),
    ).fetchone()
    assert finished_poison == 1
