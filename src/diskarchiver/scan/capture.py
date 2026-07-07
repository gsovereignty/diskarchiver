"""The fused scan+hash+tee+disposition per-drive pipeline (§11.2.4, D2-10/D2-12).

``capture_drive`` is a NEW sibling to :func:`diskarchiver.scan.pipeline.scan_drive`
(D2-11 — ``scan_drive`` is never modified). It walks one drive read-only in the
same deterministic byte-lex order, and for every readable regular file it performs
the §11.2.4 *single-read* fused pass: the ONE source read that feeds BLAKE3-256
ALSO writes the keep-candidate's bytes into a CAS temp (the tee), so kept bytes
cross the bus exactly once (G2/G-12). The tee-write itself lives in the sanctioned
CAS destination-writer package (:func:`cas.store.hash_and_tee_temp`) — capture
never opens a file for writing (NFR-1); it only reads sources through that
primitive and publishes the resulting temp via the 02-09
:func:`cas.store.finalize_published_temp` protocol (fsync + re-hash from the
destination + atomic rename). capture NEVER re-opens the source for the publish
and NEVER calls ``stage_object`` (that source-copy entrypoint belongs to the
``ingest`` pass, 02-13).

Copy-avoidance (SPEC §11.2):

* **never-stage-known (#1):** an object already present in the CAS has its temp
  discarded by ``finalize_published_temp`` (``already_known``) — no re-publish.
* **never-stage-skipped (#2):** a file matching a Tier-1 *file-level* skip rule
  (``junk_always``, name/path-only, knowable BEFORE any read) is hashed +
  catalogued but NOT teed — no CAS temp is written for it.
* **fused hash+stage (#4):** the keep path opens the source once and produces the
  digest, the header sniff bytes, and the CAS temp from that single read.

Absolute D2-04 rescues force a tee even for a file that matched a skip rule: a
sensitive hit (02-06) or a Time Machine member (02-07) is ALWAYS staged so a
buried wallet or a protected backup member can never be lost. Directory-granularity
skips (backup-tree / os / cache / empty, 02-04) are resolved GLOBALLY after the
walk by ``disposition.rules.compose_object_dispositions`` and reclaimed by the
02-09 teed-then-skipped auto-clean — capture broadly tees anything not matching a
file-level skip (G1: teeing more is always safe; the cleanup reclaims).

Every row funnels through the ONE process-wide
:class:`~diskarchiver.catalog.writer.CatalogWriter`; no second write connection is
ever opened. An optional per-drive :class:`~diskarchiver.scan.health.HealthMonitor`
halts ONLY this drive on a fault (D-12), exactly as ``scan_drive`` does.
"""

from __future__ import annotations

import contextlib
import json
import os
import sys
import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass

import click

from .. import events
from ..disposition import junk
from . import hasher, signals, walk
from .pipeline import _read_header

#: One-row-per-(drive, path) upsert extended with the M1 columns
#: (``tree_instance_id`` / ``bundle_root`` / ``companion_group``) created-NULL by
#: capture and populated by the post-walk tree detectors (02-05/02-07). They are
#: intentionally ABSENT from the ON CONFLICT update clause so a re-capture never
#: clobbers a value a prior detector pass wrote (mirrors ``scan_drive``). All
#: values are bound parameters — never string-interpolated (ASVS V5).
CAPTURE_FILE_UPSERT_SQL = """
INSERT INTO files
    (drive_id, first_scan_id, scan_id, path, path_raw, size, mtime, birthtime,
     hash, mime, kind, exif, flags, error, tree_instance_id, bundle_root, companion_group)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
    error=excluded.error
"""

#: First-sight object row (pending). ON CONFLICT(hash) no-op so a repeated sighting
#: never disturbs a staged/archived state or a set sensitive flag.
OBJECT_INSERT_SQL = (
    "INSERT OR IGNORE INTO objects (hash, size, state, sensitive) VALUES (?, ?, 'pending', ?)"
)

#: A sensitive hit on ANY sighting upgrades the object to sensitive=1 (D2-04).
OBJECT_SENSITIVE_SQL = "UPDATE objects SET sensitive=1 WHERE hash=?"

#: pending → staged, only AFTER a successful CAS publish (FR-I1/FR-I4). Guarded so
#: an already-archived object is never downgraded.
OBJECT_STAGED_SQL = (
    "UPDATE objects SET state='staged', staged_at=? WHERE hash=? AND state='pending'"
)


@dataclass
class CaptureStats:
    """Rolling counters for one drive's capture generation.

    ``bytes_teed`` / ``objects_staged`` are in-run DIAGNOSTICS only: the
    authoritative tallies (files/bytes/errors/novelty/staged-keep) are derived by
    the command from COMMITTED truth, never from these counters (WR-02, mirrors
    ``commands/scan.py``).
    """

    files_seen: int = 0
    files_skipped: int = 0
    bytes_hashed: int = 0
    errors: int = 0
    halted: bool = False
    halt_reason: str | None = None
    bytes_teed: int = 0
    objects_staged: int = 0


def _is_time_machine_member(path: str) -> bool:
    """Cheap per-entry Time Machine member check (D2-04 rescue, path-shape only).

    A member of an HFS+ Time Machine store lives under a ``Backups.backupdb/``
    directory. The full protected ``tree_instances`` recording is done post-walk
    by :func:`disposition.timemachine.detect_time_machine`; this is only the
    single-read tee-eligibility rescue signal.
    """
    return "Backups.backupdb/" in (path.replace("\\", "/") + "/")


def capture_drive(
    writer,
    *,
    drive_id: int,
    scan_id: int,
    root: str | os.PathLike[str],
    platform,
    cas_store=None,
    staging_root: str | None = None,
    tee_pool=None,
    junk_rules: dict | None = None,
    sensitive_config: dict | None = None,
    bundle_config=None,
    cutoff_bytes: int = hasher.DEFAULT_MULTITHREAD_CUTOFF_BYTES,
    health_monitor=None,
    hash_fn=None,
    tee_hash_fn=None,
    publish_slots: threading.BoundedSemaphore | None = None,
    sniff_signals: bool = True,
    exif_batch=None,
    exif_executable: str | None = None,
    skip_paths: frozenset[str] | set[str] | None = None,
    progress: bool = False,
    drive_label: str = "",
    progress_interval_s: float = 5.0,
) -> CaptureStats:
    """Walk ``root`` read-only; hash + catalog + (fused) tee keep-candidates.

    FUSED mode (``cas_store`` and ``staging_root`` supplied) tees keep-candidates
    to the CAS in the single hash read and publishes each via
    ``cas_store.finalize_published_temp``. INDEX-ONLY mode (``cas_store`` None)
    hashes + catalogs + sniffs with no CAS write (the FR-I5 deferred-ingest path).

    ``hash_fn`` (default :func:`hasher.hash_file`) hashes the skip / index-only
    path; ``tee_hash_fn`` (default ``cas_store.hash_and_tee_temp``) drives the
    fused single hash+tee read and returns ``(digest, header, tmp_path)``. Both
    are injectable so a synthetic reader can drive the fault-injection /
    single-read-proof tests (parity with ``scan_drive``).
    """
    _hash = hash_fn if hash_fn is not None else hasher.hash_file
    _tee_hash = tee_hash_fn if tee_hash_fn is not None else (
        cas_store.hash_and_tee_temp if cas_store is not None else None
    )
    stats = CaptureStats()
    skip = skip_paths or frozenset()
    started = time.monotonic()
    fused = cas_store is not None and staging_root is not None and _tee_hash is not None
    header_n = signals.HEADER_SNIFF_BYTES
    exif_state = {"batch": exif_batch, "own": False, "attempted": False}

    def _derive_signals(header: bytes, path: str, abs_path: str) -> tuple:
        """MIME / kind / exif / container-flag from already-read header bytes."""
        mime = kind = exif_json = None
        extra_flags = 0
        if sniff_signals:
            mime = signals.sniff_mime(header)
            kind = signals.derive_kind(mime, header)
            if kind == "archive":
                extra_flags |= walk.FLAG_CONTAINER
            if kind == "text":
                enc = signals.sniff_text_encoding(header)
                if enc:
                    exif_json = json.dumps({"encoding": enc})
            elif kind in ("image", "video"):
                if exif_state["batch"] is None and not exif_state["attempted"]:
                    exif_state["batch"] = signals.ExifBatch(exif_executable).open()
                    exif_state["own"] = True
                    exif_state["attempted"] = True
                if exif_state["batch"] is not None:
                    data = exif_state["batch"].extract(abs_path)
                    if data:
                        exif_json = json.dumps(data)
        if bundle_config is not None:
            suffix = os.path.splitext(path)[1]
            from ..disposition import containers  # local import: optional detector

            if containers.is_container(kind, suffix, bundle_config):
                extra_flags |= walk.FLAG_CONTAINER
        return mime, kind, exif_json, extra_flags

    def _sensitive_hit(abs_path, path, name, mime, header, size) -> bool:
        if sensitive_config is None:
            return False
        from ..disposition import sensitive as sensitive_mod  # local import: optional

        hit = sensitive_mod.detect_sensitive(
            abs_path,
            filename=name,
            mime=mime,
            header_bytes=header,
            size=size,
            config=sensitive_config,
        )
        return hit is not None

    def _publish(digest: bytes, tmp_path: str, size: int) -> None:
        """Publish a teed temp via the 02-09 protocol; record staged on success."""
        gate = publish_slots
        if gate is not None:
            gate.acquire()
        try:
            result = cas_store.finalize_published_temp(tmp_path, staging_root, digest)
        finally:
            if gate is not None:
                gate.release()
        if result.published:
            stats.bytes_teed += size
            stats.objects_staged += 1
        if result.published or result.already_known:
            writer.submit(OBJECT_STAGED_SQL, [(events.utc_now(), digest)])

    def _handle(entry: walk.WalkEntry) -> bool:
        stats.files_seen += 1
        if entry.is_regular and entry.path in skip:
            stats.files_skipped += 1
            return False

        error: str | None = entry.error
        mime = kind = exif_json = None
        flags = entry.flags
        digest: bytes | None = None
        sensitive = False

        if entry.error is not None:
            stats.errors += 1
        elif entry.is_regular:
            name = entry.path.rsplit("/", 1)[-1]
            # File-level Tier-1 skip is name/path-only — knowable before any read.
            is_junk = (
                junk_rules is not None
                and junk.match_junk_always(name, entry.path, junk_rules) is not None
            )
            tm_member = _is_time_machine_member(entry.path)

            t0 = time.perf_counter()
            errno: int | None = None
            tmp_path: str | None = None
            header = b""
            try:
                if fused and (not is_junk):
                    # Keep path: ONE fused read → digest + header + teed temp.
                    digest, header, tmp_path = _tee_hash(
                        entry.abs_path, entry.size, staging_root, cutoff_bytes, header_n
                    )
                else:
                    # Skip / index-only path: hash only, header via bounded sniff.
                    digest = _hash(entry.abs_path, entry.size, cutoff_bytes)
                    if sniff_signals or sensitive_config is not None:
                        header = _read_header(entry.abs_path)
                stats.bytes_hashed += entry.size
            except OSError as exc:
                error = f"errno={exc.errno}: {exc.strerror}"
                errno = exc.errno
                stats.errors += 1
                digest = None
                if tmp_path is not None:
                    with contextlib.suppress(OSError):
                        os.unlink(tmp_path)
                    tmp_path = None
                header = b""
            latency_s = time.perf_counter() - t0
            if health_monitor is not None:
                health_monitor.observe(latency_s, errno)

            if error is None and digest is not None:
                mime, kind, exif_json, extra = _derive_signals(
                    header, entry.path, entry.abs_path
                )
                flags |= extra
                sensitive = _sensitive_hit(
                    entry.abs_path, entry.path, name, mime, header, entry.size
                )
                if sensitive:
                    from ..disposition import sensitive as sensitive_mod

                    flags = sensitive_mod.apply_force_keep(flags)

                # Object row on first sight (both modes so dedup/disposition see it).
                writer.submit(
                    OBJECT_INSERT_SQL, [(digest, entry.size, 1 if sensitive else 0)]
                )
                if sensitive:
                    writer.submit(OBJECT_SENSITIVE_SQL, [(digest,)])

                if fused:
                    rescue = sensitive or tm_member
                    if tmp_path is not None and (not is_junk or rescue):
                        # Eligible: publish the temp written during the hash read.
                        _publish(digest, tmp_path, entry.size)
                    elif tmp_path is not None:
                        # Teed but skip-ruled and not rescued: discard (never staged).
                        with contextlib.suppress(OSError):
                            os.unlink(tmp_path)
                    elif is_junk and rescue:
                        # Rare corner: a skip-ruled file that is sensitive/TM. It was
                        # hashed without a tee; a second read tees it so it is never
                        # lost (G1 correctness dominates for the rescue path).
                        with contextlib.suppress(OSError):
                            rehash, _hdr, rescue_tmp = _tee_hash(
                                entry.abs_path, entry.size, staging_root, cutoff_bytes, header_n
                            )
                            _publish(rehash, rescue_tmp, entry.size)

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
            None,
            None,
            None,
        )
        writer.submit(CAPTURE_FILE_UPSERT_SQL, [row])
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
            f"({mib_s:.1f} MiB/s), {stats.objects_staged} staged, {stats.errors} errors, "
            f"{stats.files_skipped} resumed-skipped"
        )

    source: Iterable[walk.WalkEntry] = walk.walk(root, platform)
    try:
        if progress and sys.stdout.isatty():
            label = f"capture {drive_label}".strip()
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
