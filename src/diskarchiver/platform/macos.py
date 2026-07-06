"""macOS Platform adapter (COMPLETE in M0).

Identity via ``diskutil info -plist`` (B4/Q-24), best-effort read-only remount
(R-OQ3), SMART tri-state via ``smartctl --json`` (B4/Q-23; returns ``unavailable``
cleanly when smartctl is absent, D-11), and birthtime via ``st_birthtime``
(B4/Q-21). The full RO-mount logic (Plan 01-04) and full SMART probe order
(Plan 01-04) build on these seams.
"""

from __future__ import annotations

import contextlib
import json
import os
import plistlib
import shutil
import subprocess
from collections.abc import Iterator
from datetime import UTC, datetime

from .base import (
    SMART_PASSED,
    SMART_PREFAIL,
    SMART_UNAVAILABLE,
    Platform,
    ReadOnlyResult,
    SmartResult,
    VolumeIdentity,
)

# diskutil timeout — identity is a fast local call.
_DISKUTIL_TIMEOUT_S = 15
_SMARTCTL_TIMEOUT_S = 15

# Ordered SMART device-type probe for USB bridges (B4/Q-23). ``auto`` uses the
# drivedb; the remainder are the common SAT/USB passthrough transports tried in
# turn, each bounded by a per-attempt timeout. If none yields a verdict the
# result is 'unavailable' — NEVER 'healthy' (D-11 / G-13).
_SMART_PROBE_DEVICE_TYPES = (
    "auto",
    "sat",
    "sat,12",
    "sat,16",
    "usbjmicron",
    "usbsunplus",
    "usbcypress",
)


def _media_kind_from_plist(info: dict) -> str:
    if info.get("OpticalDeviceType") is not None or info.get("OpticalMediaType") is not None:
        return "optical"
    solid_state = info.get("SolidState")
    if solid_state is True:
        return "flash"
    if solid_state is False:
        return "rotational"
    return "rotational"


def parse_diskutil_plist(plist_bytes: bytes) -> VolumeIdentity:
    """Parse ``diskutil info -plist`` output into a :class:`VolumeIdentity`.

    Pure function (no subprocess) so it is unit-testable against captured
    fixtures. Captures capacity AND free space (FR-D1/B2).
    """
    info = plistlib.loads(plist_bytes)

    capacity = info.get("TotalSize") or info.get("Size")
    free = info.get("FreeSpace")
    if free is None:
        free = info.get("APFSContainerFree")

    fs_type = (
        info.get("FilesystemType")
        or info.get("FilesystemName")
        or info.get("FilesystemUserVisibleName")
    )

    # Volume-level diskutil output rarely carries a hardware serial; the device
    # serial is resolved via IOKit/smartctl in a later plan (FR-D1). Best-effort here.
    hw_serial = info.get("IORegistryEntryName")

    return VolumeIdentity(
        uuid=info.get("VolumeUUID"),
        hw_serial=hw_serial,
        fs_type=fs_type,
        capacity_bytes=int(capacity) if capacity is not None else None,
        free_bytes=int(free) if free is not None else None,
        label=info.get("VolumeName"),
        media_kind=_media_kind_from_plist(info),
    )


class MacOSPlatform(Platform):
    def volume_identity(self, mount: str) -> VolumeIdentity:
        out = subprocess.run(
            ["diskutil", "info", "-plist", mount],
            capture_output=True,
            timeout=_DISKUTIL_TIMEOUT_S,
            check=True,
        )
        return parse_diskutil_plist(out.stdout)

    def mount_source_readonly(self, vol: str) -> ReadOnlyResult:
        # Best-effort: attempt a read-only remount, but NEVER block scan on
        # failure (R-OQ3). The code-level no-write guarantee is PRIMARY (NFR-1);
        # the full unmount/remount logic lands in Plan 01-04.
        try:
            result = subprocess.run(
                ["diskutil", "mount", "readOnly", vol],
                capture_output=True,
                timeout=_DISKUTIL_TIMEOUT_S,
            )
            if result.returncode == 0:
                return ReadOnlyResult(
                    mechanism="diskutil-mount-readonly", scope="volume", enforced_by="os-mount"
                )
        except (OSError, subprocess.SubprocessError):
            pass
        return ReadOnlyResult(mechanism="none", scope="advisory", enforced_by="code-only")

    def query_smart(self, device: str) -> SmartResult:
        # If smartctl is not installed, this is 'unavailable' — NEVER healthy
        # (D-11/G-13). The read-error/latency monitor is the primary signal.
        if shutil.which("smartctl") is None:
            return SmartResult(status=SMART_UNAVAILABLE, device_type=None)
        # Full ordered -d probe over USB bridges (B4/Q-23): try each transport in
        # turn with a per-attempt timeout; the first that yields a smart_status
        # wins. If none does, the result is 'unavailable' (never healthy).
        for dtype in _SMART_PROBE_DEVICE_TYPES:
            try:
                out = subprocess.run(
                    ["smartctl", "--json", "-H", "-d", dtype, device],
                    capture_output=True,
                    timeout=_SMARTCTL_TIMEOUT_S,
                    text=True,
                )
                payload = json.loads(out.stdout or "{}")
                smart_status = payload.get("smart_status")
                if smart_status is not None:
                    return SmartResult(
                        status=SMART_PASSED if smart_status.get("passed") else SMART_PREFAIL,
                        device_type=dtype,
                    )
            except (OSError, subprocess.SubprocessError, ValueError):
                continue
        return SmartResult(status=SMART_UNAVAILABLE, device_type=None)

    def read_birthtime(self, path: str) -> str | None:
        try:
            st = os.stat(path, follow_symlinks=False)
        except OSError:
            return None
        birthtime = getattr(st, "st_birthtime", None)
        if birthtime is None:
            return None
        return datetime.fromtimestamp(birthtime, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    @contextlib.contextmanager
    def inhibit_sleep(self) -> Iterator[None]:
        """Hold a ``caffeinate -dims`` assertion for the duration of the scan (R-OQ4).

        A weeks-long scan must run unattended without the machine idle-sleeping
        (NFR-9). ``caffeinate -dims`` prevents display/idle/system/disk sleep;
        ``-w <pid>`` ties the assertion to *this* process, so even a ``kill -9``
        of the scan lets ``caffeinate`` exit on its own (no orphaned wake-lock).
        If ``caffeinate`` is absent or fails to start we degrade to no inhibition
        — sleep prevention is best-effort and NEVER blocks a scan (completion
        notification is deferred, R-OQ4).
        """
        proc: subprocess.Popen | None = None
        if shutil.which("caffeinate") is not None:
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                proc = subprocess.Popen(
                    ["caffeinate", "-dims", "-w", str(os.getpid())],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
        try:
            yield
        finally:
            if proc is not None and proc.poll() is None:
                with contextlib.suppress(OSError):
                    proc.terminate()
