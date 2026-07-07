"""FR-Q4 path-provenance aggregation — ranked parent-directory names per object.

The read-only sibling of :mod:`diskarchiver.dedup.reports`: module-level named
SQL constants + small functions that take an ALREADY-OPEN read-only connection
(the caller supplies ``db.connect_readonly``) and issue only ``SELECT``s. The
parent-directory of each sighting is split in Python (via the ``rules._parent_
and_name`` idiom) rather than in SQL, so the query stays portable across SQLite
builds — exactly as ``reports.py`` computes basenames outside the database.

The ranked directory names an object was ever sighted under are a primary Tier-2
classification input signal (they feed the fenced untrusted-input block of the
placement/disposition prompt) and are also what the Pitfall-7 path-signal
document rules consume. Everything here is catalog-only: no write connection, no
filesystem or source read (DD-2 / FR-P5 — asserted in the tests by running over a
read-only connection, on which any write would raise).
"""

from __future__ import annotations

import sqlite3

#: Live sightings of one hash: hashed rows only, missing sightings excluded so a
#: retired/renamed location never inflates the provenance ranking (§10.2).
_LIVE_SIGHTINGS_BY_HASH_SQL = (
    "SELECT path FROM files "
    "WHERE hash = ? AND hash IS NOT NULL AND missing_since_scan_id IS NULL"
)


def _hexit(value: object) -> object:
    """Hex-encode a BLOB hash for JSON-safe, human-readable output (reports.py)."""
    if isinstance(value, (bytes, bytearray)):
        return value.hex()
    return value


def _parent_dir(path: str) -> str:
    """Drive-relative parent directory of ``path`` (portable, done in Python).

    Mirrors ``rules._parent_and_name``: normalize separators, then take
    everything before the final ``'/'``. A path with no separator yields ``""``
    (a drive-root sighting).
    """
    normalized = path.replace("\\", "/")
    parent, _, _name = normalized.rpartition("/")
    return parent


def ranked_dirs(conn: sqlite3.Connection, hash: bytes) -> list[tuple[str, int]]:  # noqa: A002
    """Ranked parent directories a ``hash`` was sighted under (FR-Q4).

    ``conn`` is a read-only connection (``db.connect_readonly``); ``hash`` is the
    raw BLAKE3 digest bytes (the ``files.hash`` catalog key). Returns
    ``(parent_dir, sighting_count)`` tuples ranked by descending frequency, ties
    broken by ascending directory name for determinism. Missing/renamed sightings
    are excluded. SELECT-only — no write, no source read.
    """
    counts: dict[str, int] = {}
    for (path,) in conn.execute(_LIVE_SIGHTINGS_BY_HASH_SQL, (hash,)):
        directory = _parent_dir(path)
        counts[directory] = counts.get(directory, 0) + 1
    return sorted(counts.items(), key=lambda item: (-item[1], item[0]))


def provenance_for_hashes(
    conn: sqlite3.Connection,
    hashes: list[bytes],
) -> dict[str, list[tuple[str, int]]]:
    """Batch :func:`ranked_dirs` for many hashes (the Tier-2 prompt builder input).

    Returns a dict keyed by the **hex-encoded** hash (a JSON-safe output-boundary
    key, per the ``reports.py`` ``_hexit`` convention) mapping to that object's
    ranked parent-directory list. Read-only; no source read.
    """
    return {_hexit(h): ranked_dirs(conn, h) for h in hashes}
