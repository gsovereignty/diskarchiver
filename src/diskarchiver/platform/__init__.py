"""Platform adapter package (DD-11) — the only OS boundary.

Re-exports the interface, value types, and the ``get_platform()`` factory so the
core imports from ``diskarchiver.platform`` without knowing the concrete OS.
"""

from __future__ import annotations

from .base import (
    Platform,
    ReadOnlyResult,
    SmartResult,
    VolumeIdentity,
    get_platform,
)

__all__ = [
    "Platform",
    "ReadOnlyResult",
    "SmartResult",
    "VolumeIdentity",
    "get_platform",
]
