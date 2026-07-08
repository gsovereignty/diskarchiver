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
fault (D-12). No source path is ever opened for writing anywhere here (NFR-1).

Resume is catalog-as-checkpoint (D-13/D-14/R-OQ1): the committed batch IS the
checkpoint (no separate journal). On a resumed generation the caller passes the
set of already-finished paths (``hash IS NOT NULL OR error IS NOT NULL`` for the
current ``scan_id``) as ``skip_paths``; those entries are re-walked in the same
deterministic byte-lex order but never re-hashed, so a ``kill -9`` costs at most
one uncommitted batch of rework (Pitfall 2). A file row is written only after the
full hash+size complete, and ``ON CONFLICT(drive_id, path) DO UPDATE`` makes
duplicate rows structurally impossible.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
import time
from collections.abc import Iterable
from dataclasses import dataclass

import click

from . import hasher, signals, walk

#: One-row-per-(drive, path) upsert (R-OQ1). Parameterized (?) — never string
#: interpolation of paths/hashes/EXIF (T-02-03 / T-05-03, ASVS V5). The FR-S5
#: signal columns (mime/kind/exif) are populated inline alongside the hash.
FILE_UPSERT_SQL = """
INSERT INTO files
    (drive_id, first_scan_id, scan_id, path, path_raw, size, mtime, birthtime,
     hash, mime, kind, exif, flags, error, excluded_reason)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(drive_id, path) DO UPDATE SET
    scan_id=excluded.scan_id,
    path_raw=excluded.path_raw,
    size=excluded.size,
    mtime=excluded.mtime,
    birthtime=excluded.birthtime,
    hash=excluded.hash,
    mime=excluded.mime,
    kind=excluded.kind,
    exif=excluded.exif,
    flags=excluded.flags,
    error=excluded.error,
    excluded_reason=excluded.excluded_reason
"""


def _read_header(path: str, n: int = signals.HEADER_SNIFF_BYTES) -> bytes:
    """Read up to ``n`` leading bytes read-only for MIME/encoding sniffing.

    A bounded read (T-05-02) taken in the same pass as the hash — no re-attach of
    the source is ever needed for a captured signal (FR-S5, single-touch G2).
    """
    try:
        with open(path, "rb") as fh:
            return fh.read(n)
    except OSError:
        return b""


@dataclass
class ScanStats:
    """Rolling counters for one drive's scan generation."""

    files_seen: int = 0
    files_skipped: int = 0  # already-finished paths skipped on a resumed generation
    bytes_hashed: int = 0
    errors: int = 0
    excluded: int = 0  # regular files matched by an --exclude/[scan].exclude pattern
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
    sniff_signals: bool = True,
    exif_batch=None,
    exif_executable: str | None = None,
    skip_paths: frozenset[str] | set[str] | None = None,
    exclude=None,
    progress: bool = False,
    drive_label: str = "",
    progress_interval_s: float = 5.0,
) -> ScanStats:
    """Walk ``root`` read-only, hash regular files, and submit rows via ``writer``.

    When a ``health_monitor`` is supplied, each regular file's read latency and
    errno feed the monitor; if it trips (``should_halt``) the walk stops for THIS
    drive only (D-12 — concurrent drives are untouched because each has its own
    monitor) and ``ScanStats.halted`` is set. ``hash_fn`` (default
    :func:`hasher.hash_file`) is injectable so a synthetic reader can drive
    fault-injection tests.

    ``skip_paths`` carries the already-finished paths of a *resumed* generation
    (D-14/R-OQ1): a regular file whose NFC path is in the set is re-walked (order
    stays deterministic) but never re-hashed — the catalog row it already produced
    is left untouched. A ``None``/empty set means a fresh generation that hashes
    everything (genuine re-verification — no silent no-op, D-14).

    ``exclude`` is an optional
    :class:`~diskarchiver.scan.exclude.ExcludeMatcher` (or ``None``). A regular
    file whose walk path matches is NEVER opened, hashed or sniffed: it still gets
    a durable ``files`` row (``hash`` NULL, ``excluded_reason`` = the matcher's
    reason) so it stays fully accounted for (G1 — exclusion is an explicit,
    audited disposition, never a silent drop), and ``ScanStats.excluded`` counts
    it. Exclusion is checked only for not-yet-done regular files (after the resume
    fast-path) and never converts a walk-error entry into an exclusion.

    When ``sniff_signals`` is set (the default), each regular file's leading
    buffer is sniffed for MIME + text-encoding (``puremagic``, no re-open) and a
    coarse ``kind`` is derived; images/video additionally get selective EXIF via
    one long-lived ``exiftool -stay_open`` process. All of this lands in the row's
    ``mime`` / ``kind`` / ``exif`` columns so classification never re-reads the
    source (FR-S5). ``exif_batch`` may be injected (else one is created lazily on
    the first media file and closed at the end); ``exif_executable`` overrides the
    exiftool path.

    ``progress`` turns on per-drive reporting (D-06): a ``click.progressbar`` when
    stdout is a TTY, else periodic per-drive summary lines every
    ``progress_interval_s`` seconds (files/bytes/errors/throughput) so an
    unattended/redirected run still shows liveness. Returns the :class:`ScanStats`.
    """
    _hash = hash_fn if hash_fn is not None else hasher.hash_file
    stats = ScanStats()
    skip = skip_paths or frozenset()
    started = time.monotonic()
    # Lazily-owned exiftool process shared across all media on this drive.
    exif_state = {"batch": exif_batch, "own": False, "attempted": False}

    def _handle(entry: walk.WalkEntry) -> bool:
        """Process one entry; return True to STOP the walk (health halt)."""
        stats.files_seen += 1
        # Resume fast-path: an already-finished path is never re-hashed (D-14).
        if entry.is_regular and entry.path in skip:
            stats.files_skipped += 1
            return False

        digest: bytes | None = None
        # A walk-time metadata-read (stat) failure is carried on the entry (FR-S4);
        # it is turned into a durable files.error row here exactly as a hash-time
        # OSError is, and hashing is skipped (there is nothing readable to hash).
        error: str | None = entry.error
        mime: str | None = None
        kind: str | None = None
        exif_json: str | None = None
        excluded_reason: str | None = None
        flags = entry.flags
        # Exclusion is checked ONLY for a not-yet-done regular file with no
        # walk-error: a matched path is recorded as an explicit, reason-tagged
        # exclusion (hash NULL) and its bytes are NEVER opened/read/sniffed (G1 /
        # NFR-1). A walk-error entry stays an error row (exclusion never masks an
        # error); the resume fast-path above already skipped already-done paths.
        if entry.error is None and entry.is_regular and exclude is not None:
            excluded_reason = exclude.match(entry.path)
        if entry.error is not None:
            # Walk-time failure: record it (no hash) and do NOT feed the health
            # monitor a read-latency sample — a stat failure has no meaningful read
            # latency, and the monitor's consecutive-error logic is fed by hash-read
            # errors only (T-08-04 durable record without a spurious health trip).
            stats.errors += 1
        elif excluded_reason is not None:
            # An excluded regular file: it is enumerated and recorded (hash NULL,
            # excluded_reason set) but its bytes are NEVER opened — no read, so no
            # hash, no MIME/kind/exif sniff, and no read-latency sample fed to the
            # health monitor (there is nothing to time). It counts as done (G1).
            stats.excluded += 1
        elif entry.is_regular:
            t0 = time.perf_counter()
            errno: int | None = None
            try:
                digest = _hash(entry.abs_path, entry.size, cutoff_bytes)
                stats.bytes_hashed += entry.size
            except OSError as exc:  # FR-S4: record, never abort on isolated error.
                # Record path (via the row), errno, and message; the row is still
                # written (hash NULL) so the error is durable and auditable.
                error = f"errno={exc.errno}: {exc.strerror}"
                errno = exc.errno
                stats.errors += 1
            latency_s = time.perf_counter() - t0
            if health_monitor is not None:
                health_monitor.observe(latency_s, errno)

            if sniff_signals and error is None:
                header = _read_header(entry.abs_path)
                mime = signals.sniff_mime(header)
                kind = signals.derive_kind(mime, header)
                if kind == "archive":
                    flags |= walk.FLAG_CONTAINER  # container = ingested whole (OR-3)
                if kind == "text":
                    enc = signals.sniff_text_encoding(header)
                    if enc:
                        # Persist the encoding signal in the exif JSON grab-bag
                        # (no dedicated column in the M0 schema, R-OQ2).
                        exif_json = json.dumps({"encoding": enc})
                elif kind in ("image", "video"):
                    if exif_state["batch"] is None and not exif_state["attempted"]:
                        exif_state["batch"] = signals.ExifBatch(exif_executable).open()
                        exif_state["own"] = True
                        exif_state["attempted"] = True
                    if exif_state["batch"] is not None:
                        data = exif_state["batch"].extract(entry.abs_path)
                        if data:
                            exif_json = json.dumps(data)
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
            mime,
            kind,
            exif_json,
            flags,
            error,
            excluded_reason,
        )
        writer.submit(FILE_UPSERT_SQL, [row])
        # A health fault halts ONLY this drive's pipeline (D-12); the row just
        # submitted flushes, then the walk stops and the caller flags suspect.
        if health_monitor is not None and health_monitor.should_halt():
            stats.halted = True
            stats.halt_reason = health_monitor.trip_reason
            return True
        return False

    def _emit_summary() -> None:
        elapsed = max(time.monotonic() - started, 1e-9)
        mib_s = stats.bytes_hashed / elapsed / (1024 * 1024)
        label = f"[{drive_label}] " if drive_label else ""
        click.echo(
            f"{label}{stats.files_seen} files, {stats.bytes_hashed} bytes "
            f"({mib_s:.1f} MiB/s), {stats.errors} errors, "
            f"{stats.excluded} excluded, {stats.files_skipped} resumed-skipped"
        )

    source: Iterable[walk.WalkEntry] = walk.walk(root, platform)
    try:
        if progress and sys.stdout.isatty():
            label = f"scan {drive_label}".strip()
            with click.progressbar(source, label=label, show_pos=True) as bar:
                for entry in bar:
                    if _handle(entry):
                        break
        else:
            last_report = time.monotonic()
            for entry in source:
                stop = _handle(entry)
                if progress and (time.monotonic() - last_report) >= progress_interval_s:
                    _emit_summary()
                    last_report = time.monotonic()
                if stop:
                    break
    finally:
        if exif_state["own"] and exif_state["batch"] is not None:
            with contextlib.suppress(Exception):
                exif_state["batch"].close()
    return stats
