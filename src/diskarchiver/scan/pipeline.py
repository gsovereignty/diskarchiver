"""The thin per-drive scan pipeline (§11.1): walk -> hash -> single writer.

``scan_drive`` walks one drive read-only (deterministic byte-lex order), hashes
every regular file with BLAKE3-256, and funnels the resulting rows through the
one process-wide :class:`~diskarchiver.catalog.writer.CatalogWriter` — it never
opens its own write connection (single-writer discipline, Pattern 1). A file row
is written only after the full hash + size are computed, so a partially-hashed
file is never recorded as complete (Pitfall 2). Idempotent
``ON CONFLICT(drive_id, path) DO UPDATE`` makes duplicate rows structurally
impossible, which is the groundwork for kill-9 resume (Plan 01-03+).

Multi-drive concurrency correctness comes entirely from the single writer;
health monitoring, resume skip-already-hashed, and signal handling are later
plans. No source path is ever opened for writing anywhere here (NFR-1).
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from . import hasher, walk

#: One-row-per-(drive, path) upsert (R-OQ1). Parameterized (?) — never string
#: interpolation of paths/hashes (T-02-03, ASVS V5).
FILE_UPSERT_SQL = """
INSERT INTO files
    (drive_id, first_scan_id, scan_id, path, path_raw, size, mtime, birthtime, hash, flags, error)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(drive_id, path) DO UPDATE SET
    scan_id=excluded.scan_id,
    path_raw=excluded.path_raw,
    size=excluded.size,
    mtime=excluded.mtime,
    birthtime=excluded.birthtime,
    hash=excluded.hash,
    flags=excluded.flags,
    error=excluded.error
"""


@dataclass
class ScanStats:
    """Rolling counters for one drive's scan generation."""

    files_seen: int = 0
    bytes_hashed: int = 0
    errors: int = 0


def scan_drive(
    writer,
    *,
    drive_id: int,
    scan_id: int,
    root: str | os.PathLike[str],
    platform,
    cutoff_bytes: int = hasher.DEFAULT_MULTITHREAD_CUTOFF_BYTES,
) -> ScanStats:
    """Walk ``root`` read-only, hash regular files, and submit rows via ``writer``.

    Returns the :class:`ScanStats` for the caller to record on the ``scans`` row.
    """
    stats = ScanStats()
    for entry in walk.walk(root, platform):
        stats.files_seen += 1
        digest: bytes | None = None
        error: str | None = None
        if entry.is_regular:
            try:
                digest = hasher.hash_file(entry.abs_path, entry.size, cutoff_bytes)
                stats.bytes_hashed += entry.size
            except OSError as exc:  # FR-S4 groundwork: record, never abort the walk.
                error = f"errno={exc.errno}: {exc.strerror}"
                stats.errors += 1
        row = (
            drive_id,
            scan_id,
            scan_id,
            entry.path,
            entry.path_raw,
            entry.size,
            entry.mtime,
            entry.birthtime,
            digest,
            entry.flags,
            error,
        )
        writer.submit(FILE_UPSERT_SQL, [row])
    return stats
