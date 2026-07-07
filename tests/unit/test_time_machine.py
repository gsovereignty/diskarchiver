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

import os
import plistlib
import sqlite3
from types import SimpleNamespace

import pytest

from diskarchiver.platform import base, macos

# ── Task 1: Platform TM enumeration seam ───────────────────────────────────────


class _MinimalPlatform(base.Platform):
    """A bare adapter implementing only the four abstract members, so the three
    TM methods fall through to the base degrade defaults."""

    def volume_identity(self, mount: str):  # pragma: no cover - trivial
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
