"""Identity matching + contradiction detection (FR-D3 / FR-D3a).

The G5 safety core of ``attach``: a mounted volume's auto-detected identity is a
*proposal only* — never trusted, never silently resolved. This module ranks the
best catalog candidate and flags reformat/swap contradictions; the human decision
in ``commands/attach`` remains authoritative.

Ranking (FR-D3, SPEC §8.1):
  1. an exact, non-NULL ``volume_uuid`` match wins outright;
  2. otherwise the best ``fs_signature`` match (``fstype|label|hw_serial|capacity``)
     — the fallback identity for no-UUID media (FAT32 / optical, G-1);
  3. otherwise ``None`` (the caller offers create-new). A stored, non-NULL UUID
     that *differs* from the observed one positively rules a record out, so a
     reused label carried by a different UUID never resolves.

Contradiction (FR-D3a): a stored non-NULL ``volume_uuid`` that differs, a
``capacity_bytes`` that differs beyond a small tolerance, or a differing
``fs_type`` each signals a reformatted or swapped drive and MUST block the bind.

Identity is NEVER keyed on the mount path (``/Volumes/NAME``) — macOS reuses and
suffixes those names (G-1).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

# Relative slack when comparing observed vs stored capacity: absorbs vendor GB vs
# GiB reporting (~6.9%) and slack-space differences on the SAME drive, while still
# catching a genuinely different-sized (swapped) drive (a size class differs by
# ≥50%). 10% clears the GB/GiB gap with margin.
CAPACITY_TOLERANCE_RATIO = 0.10


@dataclass(frozen=True)
class Match:
    """A proposed catalog match (never an authoritative resolution)."""

    slug: str
    matched_by: str  # 'volume_uuid' | 'fs_signature'
    record: Any


@dataclass(frozen=True)
class Contradiction:
    """A stored-vs-observed identity conflict that must block the bind (FR-D3a)."""

    fields: tuple[str, ...]  # subset of {'volume_uuid','capacity_bytes','fs_type'}
    reasons: tuple[str, ...]  # human-readable, one per field

    def summary(self) -> str:
        return "; ".join(self.reasons)


def _get(record: Any, key: str) -> Any:
    """Read ``key`` from a mapping, a ``sqlite3.Row``, or an attribute object."""
    if isinstance(record, Mapping):
        return record.get(key)
    try:
        return record[key]  # sqlite3.Row supports column-name indexing
    except (TypeError, KeyError, IndexError):
        return getattr(record, key, None)


def fs_signature(identity: Any) -> str:
    """Compose the stable fallback identity ``fstype|label|hw_serial|capacity``.

    NULL components render as empty strings so the signature is stable and
    comparable for no-UUID media (FR-D1 / G-1).
    """
    parts = (
        getattr(identity, "fs_type", None),
        getattr(identity, "label", None),
        getattr(identity, "hw_serial", None),
        getattr(identity, "capacity_bytes", None),
    )
    return "|".join("" if p is None else str(p) for p in parts)


def _capacity_differs(a: int, b: int) -> bool:
    if a == b:
        return False
    return abs(a - b) > max(a, b) * CAPACITY_TOLERANCE_RATIO


def propose_match(identity: Any, catalog_drives: Iterable[Any]) -> Match | None:
    """Return the single best catalog candidate for ``identity``, or ``None``.

    Ranks an exact ``volume_uuid`` match above any ``fs_signature`` match; a
    stored non-NULL UUID that differs from the observed one rules that record out
    of the signature fallback (a reused label never resolves across a UUID
    contradiction, G-1). Never creates a record.
    """
    drives = list(catalog_drives)
    obs_uuid = getattr(identity, "uuid", None)

    if obs_uuid:
        for d in drives:
            if _get(d, "volume_uuid") == obs_uuid:
                return Match(slug=_get(d, "slug"), matched_by="volume_uuid", record=d)

    sig = fs_signature(identity)
    for d in drives:
        stored_uuid = _get(d, "volume_uuid")
        # A positively-contradicting stored UUID disqualifies the signature match.
        if obs_uuid and stored_uuid and stored_uuid != obs_uuid:
            continue
        stored_sig = _get(d, "fs_signature")
        if stored_sig and stored_sig == sig:
            return Match(slug=_get(d, "slug"), matched_by="fs_signature", record=d)

    return None


def detect_contradiction(identity: Any, drive_record: Any) -> Contradiction | None:
    """Return a :class:`Contradiction` when identity signals conflict with the record.

    Checks (FR-D3a): stored non-NULL ``volume_uuid`` differs, ``capacity_bytes``
    differs beyond :data:`CAPACITY_TOLERANCE_RATIO`, or ``fs_type`` differs. NULL
    stored signals never contradict (no-UUID media). Returns ``None`` when the
    confirmed record and the observed identity are consistent.
    """
    fields: list[str] = []
    reasons: list[str] = []

    stored_uuid = _get(drive_record, "volume_uuid")
    obs_uuid = getattr(identity, "uuid", None)
    if stored_uuid and obs_uuid and stored_uuid != obs_uuid:
        fields.append("volume_uuid")
        reasons.append(f"volume UUID {obs_uuid!r} != recorded {stored_uuid!r}")

    stored_cap = _get(drive_record, "capacity_bytes")
    obs_cap = getattr(identity, "capacity_bytes", None)
    if stored_cap and obs_cap and _capacity_differs(int(stored_cap), int(obs_cap)):
        fields.append("capacity_bytes")
        reasons.append(f"capacity {obs_cap} bytes != recorded {stored_cap} bytes")

    stored_fs = _get(drive_record, "fs_type")
    obs_fs = getattr(identity, "fs_type", None)
    if stored_fs and obs_fs and stored_fs != obs_fs:
        fields.append("fs_type")
        reasons.append(f"filesystem {obs_fs!r} != recorded {stored_fs!r}")

    if not fields:
        return None
    return Contradiction(fields=tuple(fields), reasons=tuple(reasons))
