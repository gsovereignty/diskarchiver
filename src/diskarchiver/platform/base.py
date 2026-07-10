"""The Platform boundary — the ONLY place OS-specific behavior lives (DD-11).

The pure-portable core (walk, hash, catalog, CLI) never calls ``diskutil`` /
``smartctl`` / OS stat quirks directly; it depends only on this interface. This
keeps the core unit-testable with a fake adapter and makes Linux/Windows adapters
drop-in (full parity is M6/NFR-12).
"""

from __future__ import annotations

import contextlib
import errno
import os
import shutil
import sys
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path

# SMART tri-state. 'unavailable' is a first-class value and MUST NEVER be mapped
# to a healthy verdict (D-11 / G-13): it means "no positive signal, rely on the
# read-error/latency monitor".
SmartStatus = str  # one of: 'passed' | 'prefail' | 'unavailable'

# Canonical tri-state string values — the single source of truth shared by the
# platform adapters and the health interpreter (scan.health). 'unavailable' is a
# first-class value and is NEVER healthy (D-11 / G-13).
SMART_PASSED = "passed"
SMART_PREFAIL = "prefail"
SMART_UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class VolumeIdentity:
    """Full FR-D1 volume identity captured at register/attach.

    ``free_bytes`` is the B2 addition alongside §10's ``capacity_bytes``; FR-D1
    requires capacity AND free space.
    """

    uuid: str | None
    hw_serial: str | None
    fs_type: str | None
    capacity_bytes: int | None
    free_bytes: int | None
    label: str | None
    media_kind: str  # 'rotational' | 'flash' | 'optical' | 'virtual'


@dataclass(frozen=True)
class MountCandidate:
    """One currently-mounted candidate source volume for the ``register`` picker.

    Pairs a mount path with its captured FR-D1 :class:`VolumeIdentity` so the
    interactive ``register`` picker can render distinguishing columns (label,
    fs_type, capacity, free space, media_kind) and then register the chosen mount
    without a second identity definition. Produced only by the READ-ONLY
    :meth:`Platform.list_volumes` enumeration (NFR-1/G5).
    """

    mount: str
    identity: VolumeIdentity


@dataclass(frozen=True)
class ReadOnlyResult:
    """Outcome of a best-effort read-only remount attempt (R-OQ3)."""

    mechanism: str  # e.g. 'diskutil-mount-readonly' | 'none'
    scope: str  # 'volume' | 'advisory'
    enforced_by: str  # 'os-mount' | 'code-only'


@dataclass(frozen=True)
class SmartResult:
    """SMART probe result (FR-D5). ``status`` is the tri-state (never 'healthy')."""

    status: SmartStatus  # 'passed' | 'prefail' | 'unavailable'
    device_type: str | None = None


@dataclass(frozen=True)
class TimeMachineSnapshot:
    """One APFS Time Machine snapshot enumerated on macOS (FR-S12).

    ``machine`` identifies the backed-up host/volume; ``snapshot_stamp`` is the
    validated snapshot identifier (a ``com.apple.TimeMachine.<date>.local`` name);
    ``mount_point`` is set ONLY while the snapshot is mounted read-only via
    :meth:`Platform.mount_time_machine_snapshot`, else ``None``.
    """

    machine: str
    snapshot_stamp: str
    mount_point: str | None = None


# Every probe file/dir written under the destination shares this prefix so the
# cleanup sweep can find and remove them without ever touching real CAS content
# (staging/INGEST/archive stay; only ``.dap-probe-*`` scratch is deleted).
_PROBE_PREFIX = ".dap-probe-"

# NFR-10 conformance floors: a POSIX-portable target should sustain ≥255-byte
# filename components and ≥4096-byte total paths; the path probes step DOWN from
# these floors and record the achievable value (a lower value warns, DD-9).
_COMPONENT_FLOOR = 255
_PATH_FLOOR = 4096

# Small-files throughput sample size (G-16): enough to be meaningful, cheap
# enough to never dominate a preflight run.
_SMALL_FILES_SAMPLE = 20


def _write_probe(path: str) -> None:
    """Write a single byte to ``path`` via a METHOD-STYLE open (NFR-1 audit-safe).

    ``Path.open("wb")`` is the sanctioned destination-write idiom (mirrors
    ``events._append_jsonl``): the static no-source-write audit
    (``test_no_source_write``) rejects the builtin write-mode open and the
    ``write_bytes``/``write_text`` helpers but permits a method-style open.
    Probes only ever write under ``dest_root`` (T-0208-03/NFR-1).
    """
    with Path(path).open("wb") as fh:
        fh.write(b"\x00")
        fh.flush()


@dataclass(frozen=True)
class DestinationCapabilities:
    """Raw FR-I7 destination facts observed by :meth:`Platform.probe_destination`.

    This carries OBSERVATIONS only — the fatal-vs-degrade *verdict* (D2-20) lives
    in ``commands.preflight_dest`` (the Architectural Responsibility Map: the
    probe is Platform, the verdict is core). FATAL-relevant facts default
    conservative (``False``/``None``) on any probe error so a failed probe can
    never masquerade as healthy (fail-safe, DD-11/G-13); DEGRADE-relevant facts
    are recorded for warnings and never block.
    """

    # FATAL-relevant facts (D2-20 hard-block set).
    same_filesystem: bool  # cross-dir os.replace staging↔archive AND staging↔INGEST (FR-I8)
    basic_rw: bool  # create + same-dir rename + delete of a probe file
    free_bytes: int | None  # shutil.disk_usage(dest_root).free, or None if unreportable

    # DEGRADE-relevant facts (warn-and-continue; catalog + _meta stay authoritative, DD-9).
    birthtime_settable: bool
    case_sensitive: bool | None
    mtime_granularity_s: float | None
    max_component_bytes: int | None
    max_path_bytes: int | None
    filename_ok: bool | None
    small_files_per_s: float | None

    # Any probe that raised is recorded here; probe_destination NEVER re-raises
    # (T-0208-02 never-abort). Empty tuple means every probe completed cleanly.
    probe_errors: tuple[str, ...] = field(default_factory=tuple)


class Platform(ABC):
    """OS adapter interface (DD-11)."""

    @abstractmethod
    def volume_identity(self, mount: str) -> VolumeIdentity:
        """Return full FR-D1 identity (incl free_bytes) for the volume at ``mount``."""

    @abstractmethod
    def list_volumes(self) -> list[MountCandidate]:
        """READ-ONLY enumeration of currently-mounted candidate source volumes (NFR-1/G5).

        Returns one :class:`MountCandidate` per identifiable mounted volume so the
        ``register`` verb can offer an interactive picker instead of requiring a
        typed mount path. This MUST NEVER write to, remount, unmount, or otherwise
        modify any volume — both the enumeration and the per-volume identity probe
        are read-only (NFR-1/G5). A volume whose identity probe fails is skipped
        (degrade, never abort), so a single unreadable volume never breaks the pick.
        """

    @abstractmethod
    def mount_source_readonly(self, vol: str) -> ReadOnlyResult:
        """Best-effort read-only remount; never blocks scan on failure (R-OQ3)."""

    @abstractmethod
    def query_smart(self, device: str) -> SmartResult:
        """Probe SMART, returning the tri-state (unavailable when absent, D-11)."""

    @abstractmethod
    def read_birthtime(self, path: str) -> str | None:
        """Return the file's creation time as ISO-8601 UTC, or None if unavailable."""

    def inhibit_sleep(self) -> contextlib.AbstractContextManager[None]:
        """Return a context manager that inhibits system sleep for a long scan (NFR-9).

        A weeks-long campaign must not be stalled by the workstation sleeping
        mid-scan (R-OQ4/NFR-9). The default is a no-op context manager — a platform
        without a sleep-inhibit mechanism simply does not prevent sleep (graceful
        degradation, never a scan blocker). macOS overrides this with ``caffeinate``.
        """
        return contextlib.nullcontext()

    def resolve_device_node(self, mount: str) -> str | None:
        """Resolve a mount point to the backing block-device node for SMART probing (FR-D5).

        ``query_smart`` needs a real block-device node (e.g. ``/dev/disk4``), NOT a
        ``/Volumes/...`` mount path: ``smartctl -d <type> <device>`` cannot probe a
        mount path, so passing one makes every probe fail and the tri-state collapse
        to ``unavailable`` — the FR-D5 prefail gate can then never observe a real
        prefail on the primary platform.

        The DEFAULT implementation returns ``mount`` unchanged (graceful degrade):
        a platform without device-node resolution passes the value straight through,
        exactly preserving today's behavior, so skeletal Linux/Windows adapters keep
        importing with no override required. macOS overrides this to resolve the
        backing whole-disk node via a READ-ONLY ``diskutil info`` call (NFR-1/G5).

        Returns ``None`` when a node cannot be resolved; ``query_smart`` treats a
        falsy device as ``unavailable`` (fail-safe, never healthy — D-11/G-13).
        """
        return mount

    def is_time_machine_volume(self, mount: str) -> bool:
        """DEGRADE-DEFAULT: does ``mount`` hold a Time Machine backup? (FR-S12).

        The base returns ``False`` — a platform with no Time Machine knowledge
        must NEVER falsely claim a TM volume (a false positive would try to
        record protected trees a non-macOS adapter cannot walk correctly, NG7).
        Graceful degrade, never a false positive (DD-11). macOS overrides this.
        """
        return False

    def list_time_machine_snapshots(self, mount: str) -> list[TimeMachineSnapshot]:
        """DEGRADE-DEFAULT: enumerate APFS Time Machine snapshots (FR-S12).

        The base returns ``[]`` — a non-macOS host cannot enumerate APFS TM
        snapshots, so the detector (02-07) warns once and skips (NG7,
        macOS-attach-only). macOS overrides this via ``diskutil apfs
        listSnapshots``. Never raises.
        """
        return []

    def mount_time_machine_snapshot(
        self, device: str, snapshot: str
    ) -> contextlib.AbstractContextManager[str | None]:
        """DEGRADE-DEFAULT: mount an APFS TM snapshot read-only (FR-S12).

        The base returns a ``nullcontext`` yielding ``None`` — a non-macOS host
        cannot mount an APFS snapshot, so the caller sees "no mount" and skips.
        macOS overrides this with a read-only ``mount_apfs -s`` context manager
        that NEVER passes ``-o noowners`` (CVE-2020-9771 TCC bypass, T-02-07-03).
        """
        return contextlib.nullcontext(None)

    def probe_birthtime_settable(self, dest_root: str) -> bool:
        """DEGRADE-DEFAULT: report whether file creation time is settable here.

        The default is ``False`` — a platform with no birthtime-set mechanism
        honestly reports "not settable", which is a WARNING (DD-9), never fatal.
        macOS overrides this with a real set-and-read-back on APFS (D2-19). Never
        touches the OS in the default (no probe file is written).
        """
        return False

    def probe_destination(self, dest_root: str) -> DestinationCapabilities:
        """Probe ``dest_root`` for the full FR-I7 capability set (CONCRETE, DD-11).

        NOT abstract — mirrors ``resolve_device_node``'s working default so
        skeletal Linux/Windows adapters inherit a portable probe with no override.
        Creates ``staging/``, ``INGEST/`` and ``archive/`` under ``dest_root`` and
        runs each probe fenced in its own ``try/except OSError`` (T-0208-02): a
        single probe failure records into ``probe_errors`` and leaves its fact
        conservative — this method NEVER raises. Writes ONLY under ``dest_root``
        and removes every probe file in a ``finally`` (T-0208-03/NFR-1).

        The one non-negotiable fact is ``same_filesystem`` (FR-I8): a
        cross-directory ``os.replace`` between ``staging/`` ↔ ``archive/`` AND
        ``staging/`` ↔ ``INGEST/`` must both succeed with no ``EXDEV``, proving
        archive materialization is an atomic rename and never a second copy.
        """
        errors: list[str] = []
        staging = os.path.join(dest_root, "staging")
        ingest = os.path.join(dest_root, "INGEST")
        archive = os.path.join(dest_root, "archive")

        try:
            for d in (staging, ingest, archive):
                os.makedirs(d, exist_ok=True)
        except OSError as exc:
            errors.append(f"makedirs: {exc}")

        try:
            same_filesystem = self._probe_same_filesystem(staging, ingest, archive, errors)
            basic_rw = self._probe_basic_rw(staging, errors)
            free_bytes = self._probe_free_bytes(dest_root, errors)
            birthtime_settable = self._probe_birthtime_safe(dest_root, errors)
            case_sensitive = self._probe_case_sensitive(staging, errors)
            mtime_granularity_s = self._probe_mtime_granularity(staging, errors)
            max_component_bytes = self._probe_max_component(staging, errors)
            max_path_bytes = self._probe_max_path(staging, errors)
            filename_ok = self._probe_filename_ok(staging, errors)
            small_files_per_s = self._probe_small_files(staging, errors)
        finally:
            _cleanup_probes((staging, ingest, archive))

        return DestinationCapabilities(
            same_filesystem=same_filesystem,
            basic_rw=basic_rw,
            free_bytes=free_bytes,
            birthtime_settable=birthtime_settable,
            case_sensitive=case_sensitive,
            mtime_granularity_s=mtime_granularity_s,
            max_component_bytes=max_component_bytes,
            max_path_bytes=max_path_bytes,
            filename_ok=filename_ok,
            small_files_per_s=small_files_per_s,
            probe_errors=tuple(errors),
        )

    # ── individual fenced probes (each degrades conservatively, never raises) ──

    def _probe_same_filesystem(
        self, staging: str, ingest: str, archive: str, errors: list[str]
    ) -> bool:
        """FR-I8: cross-dir atomic rename staging→archive AND staging→INGEST.

        ``errno.EXDEV`` on a cross-directory ``os.replace`` means the directories
        are NOT on one filesystem → FATAL ``False``. Any other ``OSError`` is
        recorded and the fact stays conservatively ``False`` (fail-safe, never a
        healthy default — DD-11/G-13).
        """
        for dst_dir in (archive, ingest):
            name = f"{_PROBE_PREFIX}xdev"
            src = os.path.join(staging, name)
            dst = os.path.join(dst_dir, name)
            try:
                _write_probe(src)
                os.replace(src, dst)
                os.unlink(dst)
            except OSError as exc:
                with contextlib.suppress(OSError):
                    os.unlink(src)
                if exc.errno == errno.EXDEV:
                    return False  # FATAL: staging/ and dst_dir/ are not one FS (FR-I8)
                errors.append(f"same_filesystem[{os.path.basename(dst_dir)}]: {exc}")
                return False
        return True

    def _probe_basic_rw(self, staging: str, errors: list[str]) -> bool:
        """Create + same-directory rename + delete of a probe file."""
        src = os.path.join(staging, f"{_PROBE_PREFIX}rw")
        dst = os.path.join(staging, f"{_PROBE_PREFIX}rw2")
        try:
            _write_probe(src)
            os.replace(src, dst)  # same-dir atomic rename
            os.unlink(dst)
            return True
        except OSError as exc:
            for p in (src, dst):
                with contextlib.suppress(OSError):
                    os.unlink(p)
            errors.append(f"basic_rw: {exc}")
            return False

    def _probe_free_bytes(self, dest_root: str, errors: list[str]) -> int | None:
        try:
            return int(shutil.disk_usage(dest_root).free)
        except OSError as exc:
            errors.append(f"free_bytes: {exc}")
            return None

    def _probe_birthtime_safe(self, dest_root: str, errors: list[str]) -> bool:
        try:
            return bool(self.probe_birthtime_settable(dest_root))
        except OSError as exc:
            errors.append(f"birthtime_settable: {exc}")
            return False

    def _probe_case_sensitive(self, staging: str, errors: list[str]) -> bool | None:
        upper = os.path.join(staging, f"{_PROBE_PREFIX}Case")
        lower = os.path.join(staging, f"{_PROBE_PREFIX}case")
        try:
            _write_probe(upper)
            # If the lower-case spelling resolves to the just-written file, the
            # filesystem is case-INSENSITIVE (APFS default, D2-19).
            case_sensitive = not os.path.exists(lower)
            return case_sensitive
        except OSError as exc:
            errors.append(f"case_sensitive: {exc}")
            return None
        finally:
            for p in (upper, lower):
                with contextlib.suppress(OSError):
                    os.unlink(p)

    def _probe_mtime_granularity(self, staging: str, errors: list[str]) -> float | None:
        """Set two timestamps differing by a step and report the smallest
        distinguishable delta in seconds (ns → 1e-9 … whole-second → 1.0)."""
        p = os.path.join(staging, f"{_PROBE_PREFIX}mtime")
        base_ns = 1_000_000_000_000
        try:
            _write_probe(p)
            for delta_ns in (1, 1_000, 1_000_000, 1_000_000_000):
                os.utime(p, ns=(base_ns, base_ns))
                r0 = os.stat(p).st_mtime_ns
                os.utime(p, ns=(base_ns + delta_ns, base_ns + delta_ns))
                r1 = os.stat(p).st_mtime_ns
                if r0 != r1:
                    return delta_ns / 1_000_000_000
            return 1.0
        except OSError as exc:
            errors.append(f"mtime_granularity_s: {exc}")
            return None
        finally:
            with contextlib.suppress(OSError):
                os.unlink(p)

    def _probe_max_component(self, staging: str, errors: list[str]) -> int | None:
        """Step DOWN from the NFR-10 255-byte component floor to the achievable value."""
        try:
            for n in (_COMPONENT_FLOOR, 200, 150, 100, 63):
                name = f"{_PROBE_PREFIX}" + ("c" * max(1, n - len(_PROBE_PREFIX)))
                # Trim so the on-disk component is exactly n bytes where possible.
                name = name[:n]
                p = os.path.join(staging, name)
                try:
                    _write_probe(p)
                    os.unlink(p)
                    return len(os.fsencode(name))
                except OSError:
                    continue
            return None
        except OSError as exc:  # pragma: no cover - defensive
            errors.append(f"max_component_bytes: {exc}")
            return None

    def _probe_max_path(self, staging: str, errors: list[str]) -> int | None:
        """Step DOWN from the NFR-10 4096-byte path floor, nesting components."""
        made: list[str] = []
        try:
            for total in (_PATH_FLOOR, 1024, 512, _COMPONENT_FLOOR):
                cur = os.path.join(staging, f"{_PROBE_PREFIX}path")
                try:
                    os.makedirs(cur, exist_ok=True)
                    made.append(cur)
                    # Nest ~200-byte components until near the target path length.
                    while len(os.fsencode(cur)) < total - 210:
                        cur = os.path.join(cur, "p" * 200)
                        os.makedirs(cur, exist_ok=True)
                        made.append(cur)
                    leaf = os.path.join(cur, "leaf")
                    _write_probe(leaf)
                    achieved = len(os.fsencode(leaf))
                    os.unlink(leaf)
                    return achieved
                except OSError:
                    continue
            return None
        except OSError as exc:  # pragma: no cover - defensive
            errors.append(f"max_path_bytes: {exc}")
            return None
        finally:
            # Remove deepest-first; the top ``.dap-probe-path`` dir is swept by
            # _cleanup_probes as a final backstop.
            for d in sorted(set(made), key=len, reverse=True):
                with contextlib.suppress(OSError):
                    os.rmdir(d)

    def _probe_filename_ok(self, staging: str, errors: list[str]) -> bool | None:
        """Can the FS store a filename with spaces + unicode + punctuation?"""
        name = f"{_PROBE_PREFIX}n me (café) #1.txt"
        p = os.path.join(staging, name)
        try:
            _write_probe(p)
            ok = os.path.exists(p)
            return ok
        except OSError as exc:
            errors.append(f"filename_ok: {exc}")
            return False
        finally:
            with contextlib.suppress(OSError):
                os.unlink(p)

    def _probe_small_files(self, staging: str, errors: list[str]) -> float | None:
        """Write+fsync+delete N tiny files; report files/s (G-16 sample)."""
        start = time.monotonic()
        try:
            for i in range(_SMALL_FILES_SAMPLE):
                p = os.path.join(staging, f"{_PROBE_PREFIX}sf-{i}")
                with Path(p).open("wb") as fh:
                    fh.write(b"\x00")
                    fh.flush()
                    os.fsync(fh.fileno())
                os.unlink(p)
            elapsed = time.monotonic() - start
            return _SMALL_FILES_SAMPLE / elapsed if elapsed > 0 else None
        except OSError as exc:
            errors.append(f"small_files_per_s: {exc}")
            return None


def _cleanup_probes(dirs: tuple[str, ...]) -> None:
    """Best-effort removal of every ``.dap-probe-*`` entry under ``dirs`` (NFR-1).

    Removes only probe scratch — the real ``staging/``/``INGEST/``/``archive/``
    directories themselves are left intact. Never raises.
    """
    for d in dirs:
        try:
            entries = list(os.scandir(d))
        except OSError:
            continue
        for entry in entries:
            if not entry.name.startswith(_PROBE_PREFIX):
                continue
            with contextlib.suppress(OSError):
                if entry.is_dir(follow_symlinks=False):
                    shutil.rmtree(entry.path, ignore_errors=True)
                else:
                    os.unlink(entry.path)


def get_platform() -> Platform:
    """Return the Platform adapter for the current OS (factory, DD-11)."""
    if sys.platform == "darwin":
        from .macos import MacOSPlatform

        return MacOSPlatform()
    if sys.platform.startswith("linux"):
        from .linux import LinuxPlatform

        return LinuxPlatform()
    if sys.platform.startswith("win"):
        from .windows import WindowsPlatform

        return WindowsPlatform()
    raise NotImplementedError(f"no Platform adapter for sys.platform={sys.platform!r}")
