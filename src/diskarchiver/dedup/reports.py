"""Pure, read-only cross-drive dedup + novelty report queries (FR-Q1/Q2/Q3).

Every function here takes an ALREADY-OPEN :class:`sqlite3.Connection` (the command
layer supplies a read-only WAL connection via ``db.connect_readonly``) and issues
only ``SELECT`` statements over the SPEC §10 views created in migration 002 —
``v_object_locations``, ``v_dupes``, ``v_drive_novelty``. Those views stream off the
covering index ``idx_files_hash(hash, drive_id, size)`` (NFR-4 groundwork; 02-15
proves the plan with ``EXPLAIN QUERY PLAN``). Nothing here opens a connection,
writes, or touches a source path — the ``scan/signals.py`` purity discipline applied
to SQL. This mirrors the ``commands/status.py`` ``_FLEET_QUERY`` convention:
module-level named SQL constants + small functions that map cursor rows to dicts.

Conventions:

* All SQL is PARAMETERIZED (ASVS V5) — the ``hash`` filter and ``limit`` are bound,
  never string-interpolated.
* Content hashes are returned **hex-encoded** (JSON-safe + human readable). The
  optional ``hash`` filter on :func:`object_locations` accepts the raw BLAKE3 digest
  ``bytes`` (the catalog key), matching the ``files.hash`` BLOB column.
* Basenames are derived from the ``path`` column entirely in SQL (see
  :data:`_BASENAME`): the well-known SQLite idiom ``REPLACE(path, RTRIM(path,
  REPLACE(path, '/', '')), '')`` strips everything up to and including the final
  ``'/'`` (RTRIM's char-set is every non-slash char of the path, so it consumes the
  trailing basename and stops at the last slash), yielding the basename. A path with
  no slash is returned unchanged.
"""

from __future__ import annotations

import sqlite3

#: SQL fragment: the trailing path component ("basename") of the `path` column.
_BASENAME = "REPLACE(path, RTRIM(path, REPLACE(path, '/', '')), '')"


def _hexit(value: object) -> object:
    """Hex-encode a BLOB hash for JSON-safe, human-readable output."""
    if isinstance(value, (bytes, bytearray)):
        return value.hex()
    return value


# ── FR-Q2: overall duplicate factor ───────────────────────────────────────────

_OVERALL_FACTOR_SQL = """
SELECT
  (SELECT COUNT(*)            FROM v_object_locations) AS total_sightings,
  (SELECT COUNT(DISTINCT hash) FROM v_object_locations) AS distinct_objects,
  (SELECT COALESCE(SUM(size), 0) FROM v_object_locations) AS total_bytes,
  (SELECT COALESCE(SUM(size), 0)
     FROM (SELECT hash, MIN(size) AS size FROM v_object_locations GROUP BY hash)
  ) AS unique_bytes
"""


def overall_duplicate_factor(conn: sqlite3.Connection) -> dict:
    """Catalog-wide duplicate factor: count factor AND byte factor (FR-Q2).

    ``count_factor`` = total sightings / distinct objects; ``byte_factor`` =
    total sighted bytes / one-representative-per-object bytes. Both are ``0.0``
    on an empty catalog (never a ``ZeroDivisionError``).
    """
    total_sightings, distinct_objects, total_bytes, unique_bytes = conn.execute(
        _OVERALL_FACTOR_SQL
    ).fetchone()
    return {
        "total_sightings": int(total_sightings),
        "distinct_objects": int(distinct_objects),
        "count_factor": (total_sightings / distinct_objects) if distinct_objects else 0.0,
        "total_bytes": int(total_bytes),
        "unique_bytes": int(unique_bytes),
        "byte_factor": (total_bytes / unique_bytes) if unique_bytes else 0.0,
    }


# ── FR-Q2: per-drive duplicate factor ─────────────────────────────────────────

_PER_DRIVE_FACTOR_SQL = """
WITH hash_dc AS (
  SELECT hash, COUNT(DISTINCT drive_id) AS drive_count
  FROM v_object_locations
  GROUP BY hash
),
drive_obj AS (
  SELECT drive_id, hash, MIN(size) AS size
  FROM v_object_locations
  GROUP BY drive_id, hash
)
SELECT
  o.drive_id,
  d.slug,
  (SELECT COUNT(*) FROM v_object_locations x WHERE x.drive_id = o.drive_id) AS sightings,
  COUNT(*) AS distinct_objects,
  COALESCE(SUM(o.size), 0) AS bytes_total,
  COALESCE(SUM(CASE WHEN hc.drive_count > 1 THEN o.size ELSE 0 END), 0) AS bytes_elsewhere
FROM drive_obj o
JOIN hash_dc hc ON hc.hash = o.hash
JOIN drives d ON d.id = o.drive_id
GROUP BY o.drive_id, d.slug
ORDER BY d.slug
"""


def per_drive_duplicate_factor(conn: sqlite3.Connection) -> list[dict]:
    """Per drive: sighting/object counts, its dup factor, and the fraction of its
    (distinct-object) bytes also present on another drive (FR-Q2)."""
    out: list[dict] = []
    for drive_id, slug, sightings, distinct_objects, bytes_total, bytes_elsewhere in conn.execute(
        _PER_DRIVE_FACTOR_SQL
    ):
        out.append(
            {
                "drive_id": int(drive_id),
                "slug": slug,
                "sightings": int(sightings),
                "distinct_objects": int(distinct_objects),
                "dup_factor": (sightings / distinct_objects) if distinct_objects else 0.0,
                "bytes_total": int(bytes_total),
                "bytes_elsewhere": int(bytes_elsewhere),
                "elsewhere_fraction": (bytes_elsewhere / bytes_total) if bytes_total else 0.0,
            }
        )
    return out


# ── FR-Q2: largest duplicate groups ───────────────────────────────────────────

_LARGEST_GROUPS_SQL = """
SELECT hash, size, drive_count, sighting_count
FROM v_dupes
ORDER BY drive_count DESC, sighting_count DESC, size DESC
LIMIT ?
"""


def largest_duplicate_groups(conn: sqlite3.Connection, limit: int = 20) -> list[dict]:
    """The objects sighted on the most drives, with a wasted-byte estimate (FR-Q2).

    ``copies`` = distinct drives the object appears on (its cross-drive sightings);
    ``wasted_bytes`` = ``size * (copies - 1)`` (the redundant cross-drive storage).
    Ordered by ``copies`` desc, capped at ``limit``.
    """
    out: list[dict] = []
    for digest, size, drive_count, sighting_count in conn.execute(
        _LARGEST_GROUPS_SQL, (int(limit),)
    ):
        copies = int(drive_count)
        out.append(
            {
                "hash": _hexit(digest),
                "size": int(size),
                "copies": copies,
                "sighting_count": int(sighting_count),
                "wasted_bytes": int(size) * (copies - 1),
            }
        )
    return out


# ── FR-Q2 / G2: per-drive novelty (the carousel signal) ────────────────────────

_DRIVE_NOVELTY_SQL = """
SELECT n.drive_id, d.slug, n.objects_total, n.bytes_total, n.objects_novel, n.bytes_novel
FROM v_drive_novelty n
JOIN drives d ON d.id = n.drive_id
ORDER BY d.slug
"""


def drive_novelty(conn: sqlite3.Connection) -> list[dict]:
    """Per drive: object/byte totals plus objects/bytes unique to that drive (FR-Q2, G2).

    ``pure_copy`` is ``True`` when a drive holds zero novel objects — the signal that
    it can be retired without losing any unique content (protects the G1 decision).
    """
    out: list[dict] = []
    for drive_id, slug, objects_total, bytes_total, objects_novel, bytes_novel in conn.execute(
        _DRIVE_NOVELTY_SQL
    ):
        novel_objects = int(objects_novel or 0)
        out.append(
            {
                "drive_id": int(drive_id),
                "slug": slug,
                "objects_total": int(objects_total or 0),
                "bytes_total": int(bytes_total or 0),
                "novel_objects": novel_objects,
                "novel_bytes": int(bytes_novel or 0),
                "pure_copy": novel_objects == 0,
            }
        )
    return out


# ── FR-Q1: object location sets ────────────────────────────────────────────────

_OBJECT_LOCATIONS_SQL = """
SELECT hash, drive_id, path, size, mtime, birthtime
FROM v_object_locations
ORDER BY hash, drive_id, path
"""

_OBJECT_LOCATIONS_BY_HASH_SQL = """
SELECT hash, drive_id, path, size, mtime, birthtime
FROM v_object_locations
WHERE hash = ?
ORDER BY drive_id, path
"""


def object_locations(conn: sqlite3.Connection, hash: bytes | None = None) -> list[dict]:  # noqa: A002
    """One row per (object, sighting) with drive/path/mtime/birthtime (FR-Q1).

    ``hash`` (the raw BLAKE3 digest bytes) filters to a single object's sightings.
    """
    if hash is None:
        cursor = conn.execute(_OBJECT_LOCATIONS_SQL)
    else:
        cursor = conn.execute(_OBJECT_LOCATIONS_BY_HASH_SQL, (hash,))
    out: list[dict] = []
    for digest, drive_id, path, size, mtime, birthtime in cursor:
        out.append(
            {
                "hash": _hexit(digest),
                "drive_id": int(drive_id),
                "path": path,
                "size": int(size),
                "mtime": mtime,
                "birthtime": birthtime,
            }
        )
    return out


# ── FR-Q3: same-content-different-name & same-name-different-content ────────────

_SAME_CONTENT_SQL = f"""
SELECT hash,
       COUNT(DISTINCT {_BASENAME}) AS name_count,
       COUNT(*) AS sighting_count,
       GROUP_CONCAT(DISTINCT {_BASENAME}) AS names
FROM v_object_locations
GROUP BY hash
HAVING COUNT(DISTINCT {_BASENAME}) > 1
ORDER BY name_count DESC, hash
LIMIT ?
"""


def same_content_diff_name(conn: sqlite3.Connection, limit: int = 100) -> list[dict]:
    """Objects (one content hash) sighted under ≥2 distinct basenames (FR-Q3)."""
    out: list[dict] = []
    for digest, name_count, sighting_count, names in conn.execute(_SAME_CONTENT_SQL, (int(limit),)):
        out.append(
            {
                "hash": _hexit(digest),
                "name_count": int(name_count),
                "sighting_count": int(sighting_count),
                "names": sorted(names.split(",")) if names else [],
            }
        )
    return out


_SAME_NAME_SQL = f"""
SELECT {_BASENAME} AS basename,
       COUNT(DISTINCT hash) AS hash_count,
       COUNT(*) AS sighting_count
FROM v_object_locations
GROUP BY {_BASENAME}
HAVING COUNT(DISTINCT hash) > 1
ORDER BY hash_count DESC, basename
LIMIT ?
"""


def same_name_diff_content(conn: sqlite3.Connection, limit: int = 100) -> list[dict]:
    """Basenames mapped to ≥2 distinct content hashes — backup drift (FR-Q3)."""
    out: list[dict] = []
    for basename, hash_count, sighting_count in conn.execute(_SAME_NAME_SQL, (int(limit),)):
        out.append(
            {
                "basename": basename,
                "hash_count": int(hash_count),
                "sighting_count": int(sighting_count),
            }
        )
    return out
