"""Integration tests for Time Machine detection (Plan 02-07, FR-S12).

Two things that need a real filesystem / multi-module wiring:

  * the G-18a read-amplification defense — a file hardlinked across two HFS+
    snapshot directories is seen once as canonical and once as
    ``FLAG_HARDLINK_DUP`` by :func:`scan.walk.walk`, so ``capture`` reuses the
    hash rather than re-reading (~1× reads, T-02-07-02);
  * the APFS branch — snapshots enumerated by the (fake) platform are mounted
    read-only and recorded as one ``tree_instances(kind='backup:time-machine')``
    row per snapshot (detection only; folding is M3).
"""

from __future__ import annotations

import contextlib
import os
import sqlite3
from pathlib import Path

from diskarchiver.catalog import db, migrations
from diskarchiver.catalog.writer import CatalogWriter
from diskarchiver.disposition import timemachine
from diskarchiver.platform.base import TimeMachineSnapshot
from diskarchiver.scan import walk
from diskarchiver.scan.walk import FLAG_HARDLINK_DUP

_NOW = "2020-01-01T00:00:00Z"


class _NoBirthtime:
    def read_birthtime(self, path: str):
        return None


def test_hardlink_shared_file_read_once(tmp_path: Path) -> None:
    """A file shared across two HFS+ snapshot dirs via a hardlink is flagged
    ``FLAG_HARDLINK_DUP`` on its 2nd sighting — the walk descends the inode once
    and never re-reads the shared bytes (T-02-07-02)."""
    root = tmp_path / "TM"
    snap1 = root / "Backups.backupdb" / "imac" / "2020-01-01-000000" / "HD"
    snap2 = root / "Backups.backupdb" / "imac" / "2021-06-06-000000" / "HD"
    snap1.mkdir(parents=True)
    snap2.mkdir(parents=True)
    original = snap1 / "shared.bin"
    original.write_bytes(b"x" * 4096)
    # The classic Time Machine layout: the same content hardlinked into the next
    # snapshot rather than copied.
    os.link(original, snap2 / "shared.bin")

    entries = [e for e in walk.walk(os.fspath(root), _NoBirthtime()) if e.is_regular]
    shared = [e for e in entries if e.path.endswith("shared.bin")]
    assert len(shared) == 2
    dup_flags = [bool(e.flags & FLAG_HARDLINK_DUP) for e in shared]
    # Exactly one canonical (unflagged) sighting and one dup — bytes hashed ~1×.
    assert sorted(dup_flags) == [False, True]


def _fresh_catalog(tmp_path: Path) -> sqlite3.Connection:
    conn = db.connect(os.fspath(tmp_path / "catalog.sqlite"))
    migrations.apply(conn)
    return conn


def _seed_drive(conn: sqlite3.Connection) -> int:
    dev = conn.execute(
        "INSERT INTO devices (slug, physical_desc, created_at, updated_at) VALUES (?,?,?,?)",
        ("apfs-dev", "desc", _NOW, _NOW),
    ).lastrowid
    drive = conn.execute(
        "INSERT INTO drives (device_id, slug, media_kind, mount_point, attached_at, "
        "free_bytes, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
        (dev, "apfs1", "flash", "/Volumes/apfs1", _NOW, 1, _NOW, _NOW),
    ).lastrowid
    conn.execute(
        "INSERT INTO scans (drive_id, started_at, status, tool_version) VALUES (?,?,?,?)",
        (drive, _NOW, "complete", "0.1"),
    )
    conn.commit()
    return drive


class _ApfsFakePlatform:
    """A fake macOS platform whose APFS snapshot mounts a pre-populated dir."""

    def __init__(self, snap_dir: str, snapshots) -> None:
        self._snap_dir = snap_dir
        self._snaps = list(snapshots)

    def is_time_machine_volume(self, mount: str) -> bool:
        return True

    def list_time_machine_snapshots(self, mount: str):
        return list(self._snaps)

    @contextlib.contextmanager
    def mount_time_machine_snapshot(self, device: str, snapshot: str):
        yield self._snap_dir  # a read-only snapshot view

    def resolve_device_node(self, mount: str):
        return "/dev/disk9"

    def read_birthtime(self, path: str):
        return None


def test_apfs_snapshot_recorded_as_tree_instance(tmp_path: Path) -> None:
    conn = _fresh_catalog(tmp_path)
    try:
        drive = _seed_drive(conn)
        snap_dir = tmp_path / "snapmount"
        snap_dir.mkdir()
        (snap_dir / "a.txt").write_bytes(b"hello")
        (snap_dir / "b.txt").write_bytes(b"world!!")
        snaps = [
            TimeMachineSnapshot(
                machine="iMac",
                snapshot_stamp="com.apple.TimeMachine.2022-02-02-000000.local",
                mount_point=None,
            )
        ]
        platform = _ApfsFakePlatform(os.fspath(snap_dir), snaps)

        w = CatalogWriter(conn)
        w.start()
        result = timemachine.detect_time_machine(
            w, conn, drive_id=drive, mount="/Volumes/apfs1", platform=platform
        )
        w.close()
        conn.commit()

        rows = conn.execute(
            "SELECT kind, member_count, incomplete FROM tree_instances WHERE drive_id=?",
            (drive,),
        ).fetchall()
        assert len(rows) == 1  # one tree per snapshot
        assert rows[0][0] == "backup:time-machine"
        assert rows[0][1] == 2  # both files under the mounted snapshot
        assert rows[0][2] == 0  # nothing errored
        assert result.trees_recorded == 1
    finally:
        conn.close()
