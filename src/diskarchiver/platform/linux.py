"""Linux Platform adapter — skeletal in M0 (structurally present per DD-11).

Full parity (lsblk/udev identity, ``mount -o ro``, smartctl, statx birthtime) is
an M6/NFR-12 concern; the class exists now so the factory and interface are whole.
"""

from __future__ import annotations

from .base import Platform, ReadOnlyResult, SmartResult, VolumeIdentity

_MSG = "LinuxPlatform is skeletal in M0; full parity is M6 (NFR-12)."


class LinuxPlatform(Platform):
    def volume_identity(self, mount: str) -> VolumeIdentity:
        raise NotImplementedError(_MSG)

    def list_volumes(self) -> list:
        raise NotImplementedError(_MSG)

    def mount_source_readonly(self, vol: str) -> ReadOnlyResult:
        raise NotImplementedError(_MSG)

    def query_smart(self, device: str) -> SmartResult:
        raise NotImplementedError(_MSG)

    def read_birthtime(self, path: str) -> str | None:
        raise NotImplementedError(_MSG)
