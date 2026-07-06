"""Unit tests for the Platform interface + macOS adapter.

The macOS identity parse is tested against a captured ``diskutil info -plist``
fixture (pure function, no subprocess), and SMART is tested for the tri-state
``unavailable`` when smartctl is absent (D-11/G-13). Linux/Windows adapters are
asserted present-but-skeletal.
"""

from __future__ import annotations

import plistlib
import sys

import pytest

from diskarchiver.platform import base
from diskarchiver.platform.base import Platform, VolumeIdentity, get_platform
from diskarchiver.platform.linux import LinuxPlatform
from diskarchiver.platform.macos import MacOSPlatform, parse_diskutil_plist
from diskarchiver.platform.windows import WindowsPlatform

# A representative subset of `diskutil info -plist /Volumes/NAME` output.
_DISKUTIL_INFO = {
    "VolumeUUID": "1B2C3D4E-5F60-7182-93A4-B5C6D7E8F900",
    "VolumeName": "TEST-USB",
    "FilesystemType": "apfs",
    "TotalSize": 64 * 1024 * 1024 * 1024,
    "FreeSpace": 32 * 1024 * 1024 * 1024,
    "SolidState": True,
    "DeviceIdentifier": "disk4s1",
}


def _plist_bytes(info: dict) -> bytes:
    return plistlib.dumps(info)


def test_parse_diskutil_plist_captures_capacity_and_free():
    vid = parse_diskutil_plist(_plist_bytes(_DISKUTIL_INFO))
    assert isinstance(vid, VolumeIdentity)
    assert vid.capacity_bytes == 64 * 1024 * 1024 * 1024
    assert vid.free_bytes == 32 * 1024 * 1024 * 1024
    assert vid.free_bytes is not None and vid.free_bytes > 0
    assert vid.uuid == "1B2C3D4E-5F60-7182-93A4-B5C6D7E8F900"
    assert vid.label == "TEST-USB"
    assert vid.fs_type == "apfs"
    assert vid.media_kind == "flash"


def test_parse_diskutil_plist_optical_media_kind():
    info = {
        "VolumeName": "AUDIO_DVD",
        "FilesystemType": "udf",
        "TotalSize": 4_700_000_000,
        "FreeSpace": 0,
        "OpticalMediaType": "DVD-R",
    }
    vid = parse_diskutil_plist(_plist_bytes(info))
    assert vid.media_kind == "optical"
    assert vid.capacity_bytes == 4_700_000_000


def test_query_smart_unavailable_when_smartctl_absent(monkeypatch):
    # Force smartctl to be "not installed" regardless of the host.
    monkeypatch.setattr("diskarchiver.platform.macos.shutil.which", lambda name: None)
    result = MacOSPlatform().query_smart("/dev/disk4")
    assert result.status == "unavailable"
    assert result.status not in ("ok", "healthy", "passed")


def test_base_declares_volume_identity_with_free_bytes():
    # Interface names free_bytes (FR-D1/B2) and volume_identity (contract shape).
    assert "free_bytes" in VolumeIdentity.__dataclass_fields__
    assert hasattr(Platform, "volume_identity")


@pytest.mark.skipif(sys.platform != "darwin", reason="birthtime read is macOS-specific in M0")
def test_read_birthtime_returns_iso_utc(tmp_path):
    f = tmp_path / "x.txt"
    f.write_bytes(b"hi")
    bt = MacOSPlatform().read_birthtime(str(f))
    assert bt is not None
    assert bt.endswith("Z") and "T" in bt


@pytest.mark.skipif(sys.platform != "darwin", reason="factory returns macOS adapter here")
def test_get_platform_returns_macos_adapter():
    assert isinstance(get_platform(), MacOSPlatform)


@pytest.mark.parametrize("cls", [LinuxPlatform, WindowsPlatform])
def test_skeletal_adapters_raise_not_implemented(cls):
    adapter = cls()
    with pytest.raises(NotImplementedError):
        adapter.volume_identity("/mnt/x")
    with pytest.raises(NotImplementedError):
        adapter.query_smart("/dev/sdx")


def test_base_module_exposes_get_platform():
    assert callable(base.get_platform)
