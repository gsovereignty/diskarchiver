"""The Platform boundary — the ONLY place OS-specific behavior lives (DD-11).

The pure-portable core (walk, hash, catalog, CLI) never calls ``diskutil`` /
``smartctl`` / OS stat quirks directly; it depends only on this interface. This
keeps the core unit-testable with a fake adapter and makes Linux/Windows adapters
drop-in (full parity is M6/NFR-12).
"""

from __future__ import annotations

import contextlib
import sys
from abc import ABC, abstractmethod
from dataclasses import dataclass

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


class Platform(ABC):
    """OS adapter interface (DD-11)."""

    @abstractmethod
    def volume_identity(self, mount: str) -> VolumeIdentity:
        """Return full FR-D1 identity (incl free_bytes) for the volume at ``mount``."""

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
