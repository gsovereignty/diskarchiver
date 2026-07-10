"""Unit tests for Time Machine detection (Plan 02-07, FR-S12 / FR-C10).

Task 1 — the Platform TM enumeration seam:
  * the base ``Platform`` degrade defaults (False / [] / nullcontext(None)) so a
    non-macOS adapter warns-and-skips without an override (NG7, DD-11);
  * the macOS APFS ``listSnapshots`` plist parser, its subprocess-degrade, and the
    strict snapshot-name regex guard (T-02-07-04);
  * the ``mount_apfs`` argv NEVER carrying ``noowners`` / any ``-o`` option, under
    any input (T-02-07-03, CVE-2020-9771).

Task 2 — the detector:
  * an HFS+ ``Backups.backupdb/<machine>/<snapshot>/`` layout → exactly one
    ``tree_instances(kind='backup:time-machine')`` per machine+snapshot with every
    member tagged (FR-S12);
  * the ``is_protected_tree_member`` force-keep predicate (FR-C10 / D2-04);
  * a hardlink-shared file flagged ``FLAG_HARDLINK_DUP`` on the 2nd sighting by the
    scan walk (read ~1×, defeating the G-18a amplification hazard, T-02-07-02);
  * an errored member → domain-separated sentinel + ``incomplete=1`` (Pattern 4);
  * a non-macOS host → one warning, zero ``tree_instances`` rows (NG7).
"""

from __future__ import annotations

import plistlib
import sqlite3
from types import SimpleNamespace

from diskarchiver.platform import base, macos

# ── Task 1: Platform TM enumeration seam ───────────────────────────────────────


class _MinimalPlatform(base.Platform):
    """A bare adapter implementing only the four abstract members, so the three
    TM methods fall through to the base degrade defaults."""

    def volume_identity(self, mount: str):  # pragma: no cover - trivial
        raise NotImplementedError

    def list_volumes(self):  # pragma: no cover - trivial
        raise NotImplementedError

    def mount_source_readonly(self, vol: str):  # pragma: no cover - trivial
        raise NotImplementedError

    def query_smart(self, device: str):  # pragma: no cover - trivial
        raise NotImplementedError

    def read_birthtime(self, path: str):  # pragma: no cover - trivial
        return None


def test_platform_base_defaults_degrade() -> None:
    p = _MinimalPlatform()
    assert p.is_time_machine_volume("/Volumes/whatever") is False
    assert p.list_time_machine_snapshots("/Volumes/whatever") == []
    with p.mount_time_machine_snapshot("/dev/disk4", "snap") as mp:
        assert mp is None


def _listsnapshots_plist(names: list[str]) -> bytes:
    return plistlib.dumps(
        {
            "Snapshots": [
                {"SnapshotName": n, "SnapshotUUID": f"uuid-{i}", "XID": 100 + i}
                for i, n in enumerate(names)
            ]
        }
    )


def test_platform_parses_listsnapshots_plist() -> None:
    names = [
        "com.apple.TimeMachine.2020-01-01-000000.local",
        "com.apple.TimeMachine.2021-06-06-000000.local",
    ]
    snaps = macos.parse_apfs_snapshots_plist(_listsnapshots_plist(names), machine="iMac")
    assert [s.snapshot_stamp for s in snaps] == names
    assert all(isinstance(s, base.TimeMachineSnapshot) for s in snaps)
    assert all(s.machine == "iMac" for s in snaps)
    assert all(s.mount_point is None for s in snaps)


def test_platform_rejects_metacharacter_snapshot_name() -> None:
    # A metacharacter-bearing snapshot name must be dropped before it could ever
    # reach a mount_apfs argv (T-02-07-04 injection guard).
    names = [
        "com.apple.TimeMachine.2020-01-01-000000.local",  # valid
        "evil; rm -rf / #.local",  # shell metacharacters → rejected
        "../../etc/passwd",  # path traversal → rejected
    ]
    snaps = macos.parse_apfs_snapshots_plist(_listsnapshots_plist(names), machine="iMac")
    assert [s.snapshot_stamp for s in snaps] == [
        "com.apple.TimeMachine.2020-01-01-000000.local"
    ]


def test_platform_listsnapshots_degrades_on_subprocess_error(monkeypatch) -> None:
    def _boom(*_a, **_k):
        raise OSError("diskutil missing")

    monkeypatch.setattr(macos.subprocess, "run", _boom)
    assert macos.MacOSPlatform().list_time_machine_snapshots("/Volumes/TM") == []


def test_platform_listsnapshots_degrades_on_malformed_plist(monkeypatch) -> None:
    monkeypatch.setattr(
        macos.subprocess,
        "run",
        lambda *_a, **_k: SimpleNamespace(returncode=0, stdout=b"not a plist", stderr=b""),
    )
    assert macos.MacOSPlatform().list_time_machine_snapshots("/Volumes/TM") == []


def test_mount_snapshot_argv_never_contains_noowners(monkeypatch) -> None:
    calls: list[list[str]] = []

    def _fake_run(argv, **_k):
        calls.append(list(argv))
        return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr(macos.subprocess, "run", _fake_run)
    p = macos.MacOSPlatform()
    snap = "com.apple.TimeMachine.2020-01-01-000000.local"
    with p.mount_time_machine_snapshot("/dev/disk4", snap) as mp:
        assert mp is not None  # fake mount "succeeded"
    flat = [tok for argv in calls for tok in argv]
    assert "noowners" not in flat  # CVE-2020-9771 TCC bypass (T-02-07-03)
    assert "-o" not in flat  # no caller-supplied mount-options string at all
    mount_call = next(a for a in calls if a and a[0] == "mount_apfs")
    assert mount_call[1] == "-s"
    assert snap in mount_call


def test_mount_snapshot_rejects_bad_inputs(monkeypatch) -> None:
    calls: list[list[str]] = []

    def _fake_run(argv, **_k):
        calls.append(list(argv))
        return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

    monkeypatch.setattr(macos.subprocess, "run", _fake_run)
    p = macos.MacOSPlatform()
    with p.mount_time_machine_snapshot("/dev/disk4", "evil; rm -rf /") as mp:
        assert mp is None  # metacharacter snapshot rejected before argv
    with p.mount_time_machine_snapshot("not-a-dev-node", "com.apple.TimeMachine.x") as mp:
        assert mp is None  # non-/dev device rejected before argv
    assert calls == []  # subprocess NEVER invoked for a rejected input


# ── Task 2: the Time Machine detector ──────────────────────────────────────────

import contextlib  # noqa: E402

from diskarchiver.catalog.writer import CatalogWriter  # noqa: E402
from diskarchiver.selection import rules, timemachine  # noqa: E402

_NOW = "2020-01-01T00:00:00Z"


class _FakePlatform:
    """A duck-typed Platform for the detector: knobs for TM recognition."""

    def __init__(self, *, is_tm: bool = False, snapshots=None) -> None:
        self._is_tm = is_tm
        self._snaps = list(snapshots or [])

    def is_time_machine_volume(self, mount: str) -> bool:
        return self._is_tm

    def list_time_machine_snapshots(self, mount: str):
        return list(self._snaps)

    def mount_time_machine_snapshot(self, device: str, snapshot: str):
        return contextlib.nullcontext(None)

    def resolve_device_node(self, mount: str):
        return "/dev/disk9"

    def read_birthtime(self, path: str):
        return None


def _seed_drive(conn: sqlite3.Connection, slug: str = "tm1") -> tuple[int, int]:
    dev = conn.execute(
        "INSERT INTO devices (slug, physical_desc, created_at, updated_at) VALUES (?,?,?,?)",
        (slug + "-dev", "desc", _NOW, _NOW),
    ).lastrowid
    drive = conn.execute(
        "INSERT INTO drives (device_id, slug, media_kind, mount_point, attached_at, "
        "free_bytes, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
        (dev, slug, "flash", "/Volumes/" + slug, _NOW, 1, _NOW, _NOW),
    ).lastrowid
    scan = conn.execute(
        "INSERT INTO scans (drive_id, started_at, status, tool_version) VALUES (?,?,?,?)",
        (drive, _NOW, "complete", "0.1"),
    ).lastrowid
    conn.commit()
    return drive, scan


def _add(
    conn: sqlite3.Connection,
    drive: int,
    scan: int,
    path: str,
    h: bytes | None,
    *,
    size: int = 10,
    error: str | None = None,
) -> None:
    conn.execute(
        "INSERT INTO files (drive_id, first_scan_id, scan_id, path, size, mtime, hash, error) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (drive, scan, scan, path, size, _NOW, h, error),
    )
    if h is not None:
        conn.execute(
            "INSERT OR IGNORE INTO objects (hash, size, state) VALUES (?,?, 'pending')",
            (h, size),
        )
    conn.commit()


def _detect(
    conn: sqlite3.Connection, drive: int, mount: str, platform
) -> timemachine.TimeMachineResult:
    w = CatalogWriter(conn)
    w.start()
    result = timemachine.detect_time_machine(
        w, conn, drive_id=drive, mount=mount, platform=platform
    )
    w.close()
    conn.commit()
    return result


def test_is_protected_tree_member_predicate() -> None:
    assert timemachine.is_protected_tree_member("backup:time-machine") is True
    assert timemachine.is_protected_tree_member("bundle:app") is False
    assert timemachine.is_protected_tree_member(None) is False
    # The kind constant is the verbatim SPEC §10 value.
    assert timemachine.TIME_MACHINE_KIND == "backup:time-machine"


def test_hfs_layout_detected_one_tree_per_snapshot(tmp_catalog) -> None:
    drive, scan = _seed_drive(tmp_catalog)
    base_ = "Backups.backupdb/imac"
    _add(tmp_catalog, drive, scan, f"{base_}/2020-01-01-000000/Macintosh HD/a.txt", b"\x01" * 32)
    _add(tmp_catalog, drive, scan, f"{base_}/2020-01-01-000000/Macintosh HD/b.txt", b"\x02" * 32)
    _add(tmp_catalog, drive, scan, f"{base_}/2021-06-06-000000/Macintosh HD/a.txt", b"\x03" * 32)
    result = _detect(tmp_catalog, drive, "/Volumes/tm1", _FakePlatform(is_tm=True))

    rows = tmp_catalog.execute(
        "SELECT root_path, kind, member_count FROM tree_instances "
        "WHERE drive_id=? ORDER BY root_path",
        (drive,),
    ).fetchall()
    assert len(rows) == 2  # exactly one per snapshot
    assert {r[1] for r in rows} == {"backup:time-machine"}
    assert rows[0][0] == f"{base_}/2020-01-01-000000"
    assert rows[0][2] == 2  # two members in snapshot 1
    assert result.trees_recorded == 2

    # Every member file is tagged with its tree_instance_id (FR-S12).
    (untagged,) = tmp_catalog.execute(
        "SELECT COUNT(*) FROM files WHERE drive_id=? AND path LIKE ? AND tree_instance_id IS NULL",
        (drive, f"{base_}/%/Macintosh HD/%"),
    ).fetchone()
    assert untagged == 0


def test_detect_is_idempotent(tmp_catalog) -> None:
    drive, scan = _seed_drive(tmp_catalog)
    _add(
        tmp_catalog, drive, scan,
        "Backups.backupdb/imac/2020-01-01-000000/HD/a.txt", b"\x01" * 32,
    )
    _detect(tmp_catalog, drive, "/Volumes/tm1", _FakePlatform(is_tm=True))
    _detect(tmp_catalog, drive, "/Volumes/tm1", _FakePlatform(is_tm=True))  # re-run
    (count,) = tmp_catalog.execute(
        "SELECT COUNT(*) FROM tree_instances WHERE drive_id=?", (drive,)
    ).fetchone()
    assert count == 1  # UNIQUE(drive_id, root_path) + INSERT OR IGNORE


def test_errored_member_sets_incomplete(tmp_catalog) -> None:
    drive, scan = _seed_drive(tmp_catalog)
    snap = "Backups.backupdb/imac/2020-01-01-000000"
    _add(tmp_catalog, drive, scan, f"{snap}/HD/ok.txt", b"\x01" * 32)
    _add(
        tmp_catalog, drive, scan, f"{snap}/HD/locked.txt", None,
        error="errno=13: Permission denied",
    )
    _detect(tmp_catalog, drive, "/Volumes/tm1", _FakePlatform(is_tm=True))
    (incomplete,) = tmp_catalog.execute(
        "SELECT incomplete FROM tree_instances WHERE drive_id=? AND root_path=?",
        (drive, snap),
    ).fetchone()
    assert incomplete == 1  # a sentinel was folded (Pattern 4)


def test_non_macos_host_warns_and_writes_no_rows(tmp_catalog) -> None:
    drive, scan = _seed_drive(tmp_catalog)
    # A TM-shaped layout is in the catalog, but the platform cannot vouch for TM
    # handling (is_time_machine_volume False → non-macOS degrade, NG7).
    _add(
        tmp_catalog, drive, scan,
        "Backups.backupdb/imac/2020-01-01-000000/HD/a.txt", b"\x01" * 32,
    )
    result = _detect(tmp_catalog, drive, "/Volumes/tm1", _FakePlatform(is_tm=False))
    (rows,) = tmp_catalog.execute(
        "SELECT COUNT(*) FROM tree_instances WHERE drive_id=?", (drive,)
    ).fetchone()
    assert rows == 0  # nothing written on a non-macOS host
    assert result.skipped_nonmacos is True
    # Exactly ONE skip warning event was emitted.
    (warns,) = tmp_catalog.execute(
        "SELECT COUNT(*) FROM events WHERE kind='tree-tm-skipped-nonmacos'"
    ).fetchone()
    assert warns == 1


def test_tm_member_force_kept_even_inside_skip_os_dir(tmp_catalog) -> None:
    """End-to-end: a detected TM member resolves to keep even when its enclosing
    directory matches a skip:os rule — zero skips inside a TM tree (FR-C10/G1)."""
    from diskarchiver import config

    rulepack = config.load_rule_pack("junk").sections
    drive, scan = _seed_drive(tmp_catalog)
    snap = "Backups.backupdb/imac/2020-01-01-000000"
    # A >=2-marker Windows backup tree so classify would skip:os inside it.
    _add(tmp_catalog, drive, scan, f"{snap}/Windows/System32/k.dll", b"\xa1" * 32)
    _add(tmp_catalog, drive, scan, f"{snap}/Program Files/app.exe", b"\xa2" * 32)
    _add(tmp_catalog, drive, scan, f"{snap}/ProgramData/d.bin", b"\xa3" * 32)
    tm_hash = b"\xb0" * 32
    _add(tmp_catalog, drive, scan, f"{snap}/Windows/System32/tm.dll", tm_hash)

    _detect(tmp_catalog, drive, "/Volumes/tm1", _FakePlatform(is_tm=True))

    w = CatalogWriter(tmp_catalog)
    w.start()
    rules.compose_object_selections(tmp_catalog, w, drive, rulepack)
    w.close()
    tmp_catalog.commit()

    (category,) = tmp_catalog.execute(
        "SELECT category FROM classifications "
        "WHERE hash=? AND stage='disposition' AND tier='rule'",
        (tm_hash,),
    ).fetchone()
    assert category == "keep"  # TM rescue fires against an all-skip:os verdict
