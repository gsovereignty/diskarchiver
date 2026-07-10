"""Unit tests for the destination-capability probes (FR-I7/I8, D2-20).

The probes live on the ``Platform`` interface (DD-11). These tests exercise the
CONCRETE, portable ``probe_destination`` on the base class and the macOS
birthtime set-and-read-back override, proving:

* a same-filesystem destination reports the FATAL facts healthy (same_filesystem,
  basic_rw, positive free_bytes) with no probe errors;
* a cross-directory rename raising ``OSError(EXDEV)`` collapses ``same_filesystem``
  to ``False`` WITHOUT any exception escaping (T-0208-01/T-0208-04 fail-safe);
* a ``shutil.disk_usage`` failure degrades ``free_bytes`` to ``None`` and records
  the error, still returning a result (T-0208-02 never-abort);
* the base ``probe_birthtime_settable`` degrade-default returns ``False`` without
  touching the OS, and the macOS override returns a ``bool`` and never raises;
* no probe writes outside ``dest_root`` and every probe file is cleaned up
  (T-0208-03 no-source-write).
"""

from __future__ import annotations

import errno
import os
import shutil
import sys

import pytest

from diskarchiver.platform.base import DestinationCapabilities, Platform


class _MinimalPlatform(Platform):
    """A concrete Platform that implements only the abstract seams.

    Lets us exercise the CONCRETE ``probe_destination`` / degrade-default
    ``probe_birthtime_settable`` without a real OS adapter (mirrors how skeletal
    Linux/Windows adapters inherit the portable probes).
    """

    def volume_identity(self, mount):  # pragma: no cover - not exercised here
        raise NotImplementedError

    def list_volumes(self):  # pragma: no cover - not exercised here
        raise NotImplementedError

    def mount_source_readonly(self, vol):  # pragma: no cover
        raise NotImplementedError

    def query_smart(self, device):  # pragma: no cover
        raise NotImplementedError

    def read_birthtime(self, path):  # pragma: no cover
        return None


def _dest(tmp_path):
    """A destination root whose staging/INGEST/archive share one filesystem."""
    dest = tmp_path / "dest"
    for sub in ("staging", "INGEST", "archive"):
        (dest / sub).mkdir(parents=True, exist_ok=True)
    return dest


def _no_probe_residue(dest) -> bool:
    """True when no probe file/dir remains under any CAS subdirectory."""
    for sub in ("staging", "INGEST", "archive"):
        d = dest / sub
        for entry in d.iterdir():
            if entry.name.startswith(".dap-probe-"):
                return False
    return True


def test_same_filesystem_dest_reports_fatal_facts_healthy(tmp_path):
    dest = _dest(tmp_path)
    caps = _MinimalPlatform().probe_destination(os.fspath(dest))

    assert isinstance(caps, DestinationCapabilities)
    assert caps.same_filesystem is True
    assert caps.basic_rw is True
    assert isinstance(caps.free_bytes, int)
    assert caps.free_bytes > 0
    assert caps.probe_errors == ()
    assert _no_probe_residue(dest)


def test_cross_dir_exdev_makes_same_filesystem_false_without_raising(tmp_path, monkeypatch):
    dest = _dest(tmp_path)
    real_replace = os.replace

    def fake_replace(src, dst, *a, **k):
        # Only a CROSS-parent-directory move raises EXDEV; same-dir renames (the
        # basic_rw probe) still succeed so we isolate the FR-I8 fatal fact.
        if os.path.dirname(src) != os.path.dirname(dst):
            raise OSError(errno.EXDEV, "Cross-device link")
        return real_replace(src, dst, *a, **k)

    monkeypatch.setattr(os, "replace", fake_replace)

    caps = _MinimalPlatform().probe_destination(os.fspath(dest))

    assert caps.same_filesystem is False
    # The FR-I8 fatal fact collapsed, but no exception escaped and the other
    # FATAL facts are still observed.
    assert caps.basic_rw is True
    assert caps.free_bytes is not None
    assert _no_probe_residue(dest)


def test_disk_usage_failure_degrades_free_bytes_and_records_error(tmp_path, monkeypatch):
    dest = _dest(tmp_path)

    def boom(_path):
        raise OSError(errno.EIO, "cannot stat")

    monkeypatch.setattr(shutil, "disk_usage", boom)

    caps = _MinimalPlatform().probe_destination(os.fspath(dest))

    assert caps.free_bytes is None
    assert caps.probe_errors  # non-empty
    assert isinstance(caps, DestinationCapabilities)
    assert _no_probe_residue(dest)


def test_base_probe_birthtime_settable_is_false_without_touching_os(tmp_path):
    # The degrade-default honestly reports "not settable" — a warning, never fatal.
    assert _MinimalPlatform().probe_birthtime_settable(os.fspath(tmp_path)) is False


def test_probe_destination_calls_birthtime_probe(tmp_path, monkeypatch):
    dest = _dest(tmp_path)
    calls = {"n": 0}

    def fake_birthtime(self, dest_root):
        calls["n"] += 1
        return False

    monkeypatch.setattr(Platform, "probe_birthtime_settable", fake_birthtime)
    caps = _MinimalPlatform().probe_destination(os.fspath(dest))
    assert calls["n"] == 1
    assert caps.birthtime_settable is False
    # Degrade facts recorded but never alter the FATAL facts.
    assert caps.same_filesystem is True
    assert caps.basic_rw is True


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS birthtime override")
def test_macos_birthtime_probe_returns_bool_never_raises(tmp_path):
    from diskarchiver.platform.macos import MacOSPlatform

    dest = _dest(tmp_path)
    result = MacOSPlatform().probe_birthtime_settable(os.fspath(dest / "staging"))
    assert isinstance(result, bool)
    assert _no_probe_residue(dest)


def test_degrade_facts_do_not_alter_fatal_facts(tmp_path):
    dest = _dest(tmp_path)
    caps = _MinimalPlatform().probe_destination(os.fspath(dest))
    # birthtime not settable on the minimal platform (degrade default False),
    # but the FATAL trio is untouched.
    assert caps.birthtime_settable is False
    assert caps.same_filesystem is True
    assert caps.basic_rw is True
    assert caps.free_bytes is not None
