"""The thin per-drive scan pipeline (§11.1): walk -> hash -> single writer.

``scan_drive`` walks one drive read-only (deterministic byte-lex order), hashes
every regular file with BLAKE3-256, and funnels the resulting rows through the
one process-wide :class:`~diskarchiver.catalog.writer.CatalogWriter` — it never
opens its own write connection (single-writer discipline, Pattern 1). A file row
is written only after the full hash + size are computed, so a partially-hashed
file is never recorded as complete (Pitfall 2). Idempotent
``ON CONFLICT(drive_id, path) DO UPDATE`` makes duplicate rows structurally
impossible, which is the groundwork for kill-9 resume (Plan 01-03+).

Multi-drive concurrency correctness comes entirely from the single writer. An
optional per-drive :class:`~diskarchiver.scan.health.HealthMonitor` (Plan 01-04)
consumes each read's latency/errno and halts ONLY this drive's pipeline on a
fault (D-12); resume skip-already-hashed and signal handling are later plans. No
source path is ever opened for writing anywhere here (NFR-1).
"""

from __future__ import annotations

import os
import time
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
    halted: bool = False  # True if the health monitor halted THIS drive (FR-D5/D-12)
    halt_reason: str | None = None


def scan_drive(
    writer,
    *,
    drive_id: int,
    scan_id: int,
    root: str | os.PathLike[str],
    platform,
    cutoff_bytes: int = hasher.DEFAULT_MULTITHREAD_CUTOFF_BYTES,
    health_monitor=None,
    hash_fn=None,
) -> ScanStats:
    """Walk ``root`` read-only, hash regular files, and submit rows via ``writer``.

    When a ``health_monitor`` is supplied, each regular file's read latency and
    errno feed the monitor; if it trips (``should_halt``) the walk stops for THIS
    drive only (D-12 — concurrent drives are untouched because each has its own
    monitor) and ``ScanStats.halted`` is set. ``hash_fn`` (default
    :func:`hasher.hash_file`) is injectable so a synthetic reader can drive
    fault-injection tests. Returns the :class:`ScanStats` for the caller.
    """
    _hash = hash_fn if hash_fn is not None else hasher.hash_file
    stats = ScanStats()
    for entry in walk.walk(root, platform):
        stats.files_seen += 1
        digest: bytes | None = None
        error: str | None = None
        if entry.is_regular:
            t0 = time.perf_counter()
            errno: int | None = None
            try:
                digest = _hash(entry.abs_path, entry.size, cutoff_bytes)
                stats.bytes_hashed += entry.size
            except OSError as exc:  # FR-S4: record, never abort on an isolated error.
                error = f"errno={exc.errno}: {exc.strerror}"
                errno = exc.errno
                stats.errors += 1
            latency_s = time.perf_counter() - t0
            if health_monitor is not None:
                health_monitor.observe(latency_s, errno)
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
        # A health fault halts ONLY this drive's pipeline (D-12); flush the row
        # already submitted, then stop the walk and let the caller flag suspect.
        if health_monitor is not None and health_monitor.should_halt():
            stats.halted = True
            stats.halt_reason = health_monitor.trip_reason
            break
    return stats
