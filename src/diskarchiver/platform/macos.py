"""macOS Platform adapter (COMPLETE in M0).

Identity via ``diskutil info -plist`` (B4/Q-24), best-effort read-only remount
(R-OQ3), SMART tri-state via ``smartctl --json`` (B4/Q-23; returns ``unavailable``
cleanly when smartctl is absent, D-11), and birthtime via ``st_birthtime``
(B4/Q-21). The full RO-mount logic (Plan 01-04) and full SMART probe order
(Plan 01-04) build on these seams.
"""

from __future__ import annotations

import contextlib
import ctypes
import json
import os
import plistlib
import re
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

from .base import (
    SMART_PASSED,
    SMART_PREFAIL,
    SMART_UNAVAILABLE,
    MountCandidate,
    Platform,
    ReadOnlyResult,
    SmartResult,
    TimeMachineSnapshot,
    VolumeIdentity,
)

# setattrlist(2) constants for setting ATTR_CMN_CRTIME (creation/birthtime) on
# APFS/HFS+ (D2-19). ``bitmapcount`` MUST be ATTR_BIT_MAP_COUNT (5); ATTR_CMN_CRTIME
# in the common-attributes word carries a struct timespec payload.
_ATTR_BIT_MAP_COUNT = 5
_ATTR_CMN_CRTIME = 0x00000200


class _Attrlist(ctypes.Structure):
    _fields_ = (
        ("bitmapcount", ctypes.c_ushort),
        ("reserved", ctypes.c_ushort),
        ("commonattr", ctypes.c_uint),
        ("volattr", ctypes.c_uint),
        ("dirattr", ctypes.c_uint),
        ("fileattr", ctypes.c_uint),
        ("forkattr", ctypes.c_uint),
    )


class _Timespec(ctypes.Structure):
    _fields_ = (("tv_sec", ctypes.c_long), ("tv_nsec", ctypes.c_long))


def _set_birthtime(path: str, epoch_sec: int) -> bool:
    """Set ``path``'s creation time via ``setattrlist(2)``; ``True`` on success.

    Returns ``False`` (never raises) if libc, the syscall, or the FS does not
    support it — the caller degrades to "not settable" (a warning, D2-19/DD-11).
    """
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        al = _Attrlist()
        al.bitmapcount = _ATTR_BIT_MAP_COUNT
        al.commonattr = _ATTR_CMN_CRTIME
        ts = _Timespec(tv_sec=epoch_sec, tv_nsec=0)
        rc = libc.setattrlist(
            os.fsencode(path),
            ctypes.byref(al),
            ctypes.byref(ts),
            ctypes.sizeof(ts),
            0,
        )
        return rc == 0
    except (OSError, AttributeError, ValueError, TypeError):
        return False

# diskutil timeout — identity is a fast local call.
_DISKUTIL_TIMEOUT_S = 15
_SMARTCTL_TIMEOUT_S = 15

# A strictly-validated macOS block-device node: ``/dev/diskN`` optionally with an
# ``sN`` slice suffix (e.g. ``/dev/disk4`` or ``/dev/disk4s1``). Anything that does
# not match — a value not under ``/dev/``, a mount path, or a string carrying shell
# metacharacters — is rejected before it is ever handed to ``smartctl`` (T-10-01
# injection guard). A rejected value resolves to ``None`` → ``unavailable``.
_DEV_NODE_RE = re.compile(r"\A/dev/disk\d+(s\d+)*\Z")

# A strictly-validated APFS snapshot name: dots, digits, ASCII letters, hyphen and
# underscore only (matching the ``com.apple.TimeMachine.<date>.local`` shape).
# Anything carrying a shell metacharacter, whitespace, a path separator, or a
# ``..`` traversal is rejected BEFORE it can reach a ``mount_apfs`` argv (T-02-07-04
# injection guard, analogous to ``_DEV_NODE_RE``). A rejected name is dropped.
_APFS_SNAPSHOT_NAME_RE = re.compile(r"\A[A-Za-z0-9][A-Za-z0-9._\-]{0,254}\Z")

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


def _list_volume_mounts(volumes_dir: str) -> list[str]:
    """Return the child mount paths under ``volumes_dir``, skipping the boot volume.

    Pure, READ-ONLY helper (``os.scandir`` + ``os.path.realpath`` only — no write,
    mount, or remount, NFR-1/G5) so it is unit-testable against a tmp directory of
    fake volume dirs. The macOS boot/root volume surfaces under ``/Volumes`` as a
    symlink whose ``realpath`` resolves to ``/``; it is excluded so the register
    picker only offers real removable candidate volumes. Entries whose realpath
    cannot be resolved are skipped. Results are sorted for a stable pick order.
    """
    mounts: list[str] = []
    with os.scandir(volumes_dir) as it:
        for entry in it:
            try:
                if os.path.realpath(entry.path) == "/":
                    continue  # skip the boot/root volume symlink
            except OSError:
                continue
            mounts.append(entry.path)
    return sorted(mounts)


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


def parse_apfs_snapshots_plist(plist_bytes: bytes, *, machine: str) -> list[TimeMachineSnapshot]:
    """Parse ``diskutil apfs listSnapshots -plist`` output into snapshot records.

    Pure function (no subprocess) so it is unit-testable against captured
    fixtures, mirroring :func:`parse_diskutil_plist`. Each snapshot's
    ``SnapshotName`` is VALIDATED against :data:`_APFS_SNAPSHOT_NAME_RE` before it
    is accepted — a name carrying shell metacharacters, whitespace, a separator,
    or a ``..`` traversal is DROPPED so it can never reach a ``mount_apfs`` argv
    (T-02-07-04). A malformed plist raises ``ValueError`` (``plistlib`` invalid
    file), which the calling override catches and degrades to ``[]``.
    """
    data = plistlib.loads(plist_bytes)
    if not isinstance(data, dict):
        return []
    entries = data.get("Snapshots")
    if not isinstance(entries, list):
        return []
    snapshots: list[TimeMachineSnapshot] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        name = entry.get("SnapshotName")
        if not isinstance(name, str) or _APFS_SNAPSHOT_NAME_RE.match(name) is None:
            continue  # reject malformed / metacharacter-bearing snapshot names
        snapshots.append(
            TimeMachineSnapshot(machine=machine, snapshot_stamp=name, mount_point=None)
        )
    return snapshots


class MacOSPlatform(Platform):
    def volume_identity(self, mount: str) -> VolumeIdentity:
        out = subprocess.run(
            ["diskutil", "info", "-plist", mount],
            capture_output=True,
            timeout=_DISKUTIL_TIMEOUT_S,
            check=True,
        )
        return parse_diskutil_plist(out.stdout)

    def list_volumes(self) -> list[MountCandidate]:
        """OVERRIDE: enumerate mounted candidate volumes under ``/Volumes`` (READ-ONLY).

        Scans ``/Volumes`` via :func:`_list_volume_mounts` (skipping the boot
        volume), then probes each remaining mount with the existing READ-ONLY
        :meth:`volume_identity` (``diskutil info -plist``). A volume whose probe
        raises is SKIPPED (``continue``) rather than aborting the whole
        enumeration — the same degrade-never-raise discipline as
        ``resolve_device_node`` / ``list_time_machine_snapshots``. Uses ONLY
        read-only operations; no write/mount/unmount/remount call is made (NFR-1/G5).
        """
        candidates: list[MountCandidate] = []
        for mount in _list_volume_mounts("/Volumes"):
            try:
                identity = self.volume_identity(mount)
            except (OSError, subprocess.SubprocessError, ValueError):
                continue  # degrade past a probe-failing volume; never abort the pick
            candidates.append(MountCandidate(mount=mount, identity=identity))
        return candidates

    def resolve_device_node(self, mount: str) -> str | None:
        """Resolve a ``/Volumes/...`` mount to its backing whole-disk ``/dev`` node (FR-D5).

        ``smartctl -d <type> <device>`` requires a block-device node, not a mount
        path; this READS the node from ``diskutil info -plist <mount>`` (a READ-ONLY
        verb — NEVER ``mount``/``unmount``/``erase``/``repair``, so NFR-1/G5 hold),
        prefers the whole-disk ``ParentWholeDisk`` (e.g. ``disk4`` → ``/dev/disk4``)
        so SMART probes the physical device, and falls back to the slice-level
        ``DeviceNode`` (e.g. ``/dev/disk4s1``).

        The result is VALIDATED against a strict ``/dev/disk<N>[s<N>]`` pattern
        before it is returned (T-10-01 injection guard): a value not under ``/dev/``
        or carrying shell metacharacters is rejected. Returns ``None`` on any
        failure — an unresolvable node, a missing key, a timeout, or a malformed
        plist — and NEVER raises. ``query_smart(None)`` is then ``unavailable``
        (fail-safe, never healthy — D-11/G-13).
        """
        try:
            out = subprocess.run(
                ["diskutil", "info", "-plist", mount],
                capture_output=True,
                timeout=_DISKUTIL_TIMEOUT_S,
                check=True,
            )
            info = plistlib.loads(out.stdout)
        except (OSError, subprocess.SubprocessError, ValueError):
            return None
        if not isinstance(info, dict):
            return None

        parent = info.get("ParentWholeDisk")
        node: str | None = None
        if isinstance(parent, str) and parent:
            node = parent if parent.startswith("/dev/") else f"/dev/{parent}"
        else:
            device_node = info.get("DeviceNode")
            if isinstance(device_node, str) and device_node:
                node = device_node

        if node is None or _DEV_NODE_RE.match(node) is None:
            return None
        return node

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
        # Fail-safe: a falsy/None device (an unresolvable node) is 'unavailable',
        # NEVER healthy (D-11/G-13). This short-circuits before the probe loop so a
        # None never reaches smartctl's argv.
        if not device:
            return SmartResult(status=SMART_UNAVAILABLE, device_type=None)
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

    def probe_birthtime_settable(self, dest_root: str) -> bool:
        """OVERRIDE: real APFS set-and-read-back of a file's creation time (D2-19).

        Writes a probe file under ``dest_root``, sets its creation time via
        ``setattrlist(2)``, reads it back through :meth:`read_birthtime`, and
        returns ``True`` only when the round-trip MATCHES. On ANY failure — an
        unavailable syscall, an FS that ignores the set, an OSError — it returns
        ``False`` and degrades (never raises), mirroring the ``try/except
        (OSError, subprocess.SubprocessError, ValueError)`` discipline in
        ``resolve_device_node``. birthtime-settability is a DEGRADE fact (a
        warning), never fatal.

        Note: APFS default is case-INSENSITIVE (D2-19), so ``preflight-dest`` will
        record ``case_sensitive=False`` on the reference mount — a recorded degrade
        fact (matters for M3 path-collision, not the M1 hash-addressed CAS).
        """
        probe = os.path.join(dest_root, ".dap-probe-birthtime")
        # 2001-01-01T00:00:00Z — a fixed, unambiguous target well clear of "now".
        target = datetime(2001, 1, 1, 0, 0, 0, tzinfo=UTC)
        expected = target.strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            with Path(probe).open("wb") as fh:
                fh.write(b"\x00")
                fh.flush()
            if not _set_birthtime(probe, int(target.timestamp())):
                return False
            return self.read_birthtime(probe) == expected
        except (OSError, subprocess.SubprocessError, ValueError):
            return False
        finally:
            with contextlib.suppress(OSError):
                os.unlink(probe)

    def is_time_machine_volume(self, mount: str) -> bool:
        """OVERRIDE: is ``mount`` a Time Machine backup volume? (FR-S12).

        Two eras, both READ-ONLY (NFR-1/G5): the HFS+ era exposes a
        ``Backups.backupdb`` directory at the volume root; the APFS era carries
        ``com.apple.TimeMachine.*`` snapshots enumerated via
        :meth:`list_time_machine_snapshots`. Degrades to ``False`` on any error —
        never a false positive, never raises (DD-11).
        """
        with contextlib.suppress(OSError):
            if os.path.isdir(os.path.join(mount, "Backups.backupdb")):
                return True
        for snap in self.list_time_machine_snapshots(mount):
            if snap.snapshot_stamp.startswith("com.apple.TimeMachine"):
                return True
        return False

    def list_time_machine_snapshots(self, mount: str) -> list[TimeMachineSnapshot]:
        """OVERRIDE: enumerate APFS TM snapshots via ``diskutil apfs listSnapshots``.

        Runs ``diskutil apfs listSnapshots -plist <mount>`` (a READ-ONLY verb —
        NEVER ``mount``/``erase``, so NFR-1/G5 hold), bounded by
        ``_DISKUTIL_TIMEOUT_S`` with ``check=True``, and parses via
        :func:`parse_apfs_snapshots_plist` (which validates every snapshot name).
        Degrades to ``[]`` on ANY failure — missing binary, non-zero exit,
        timeout, or malformed plist — and NEVER raises (the ``ExifBatch`` degrade
        discipline). ``tmutil`` is deliberately not used (too limited, OR-8).
        """
        machine = os.path.basename(os.path.normpath(mount)) or mount
        try:
            out = subprocess.run(
                ["diskutil", "apfs", "listSnapshots", "-plist", mount],
                capture_output=True,
                timeout=_DISKUTIL_TIMEOUT_S,
                check=True,
            )
            return parse_apfs_snapshots_plist(out.stdout, machine=machine)
        except (OSError, subprocess.SubprocessError, ValueError):
            return []

    @contextlib.contextmanager
    def mount_time_machine_snapshot(self, device: str, snapshot: str) -> Iterator[str | None]:
        """OVERRIDE: mount an APFS TM snapshot READ-ONLY via ``mount_apfs -s``.

        Constructs ``mount_apfs -s <snapshot> <device> <mountpoint>`` and unmounts
        in ``finally``. It MUST build its argv WITHOUT ``-o noowners`` and MUST NOT
        accept any caller-supplied mount-options string (CVE-2020-9771 TCC bypass,
        T-02-07-03): Full Disk Access + root are REQUESTED, never bypassed. Both
        ``device`` and ``snapshot`` are strictly validated (``_DEV_NODE_RE`` /
        ``_APFS_SNAPSHOT_NAME_RE``) before either reaches argv (T-02-07-04); a
        rejected value yields ``None`` and NEVER spawns a subprocess. On any mount
        failure it yields ``None`` and degrades (never raises).
        """
        if (
            not device
            or _DEV_NODE_RE.match(device) is None
            or _APFS_SNAPSHOT_NAME_RE.match(snapshot) is None
        ):
            yield None
            return
        mountpoint = tempfile.mkdtemp(prefix=".dap-tm-snap-")
        try:
            try:
                # NOTE: no '-o noowners' and no caller option string — EVER (T-02-07-03).
                subprocess.run(
                    ["mount_apfs", "-s", snapshot, device, mountpoint],
                    capture_output=True,
                    timeout=_DISKUTIL_TIMEOUT_S,
                    check=True,
                )
            except (OSError, subprocess.SubprocessError):
                yield None
                return
            yield mountpoint
        finally:
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                subprocess.run(
                    ["umount", mountpoint],
                    capture_output=True,
                    timeout=_DISKUTIL_TIMEOUT_S,
                )
            with contextlib.suppress(OSError):
                os.rmdir(mountpoint)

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
