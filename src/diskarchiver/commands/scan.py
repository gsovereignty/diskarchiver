"""``scan`` — read-only BLAKE3 walk of a bound volume into the catalog (FR-S*).

Resolves the scan target ONLY from the persisted ``drives.mount_point`` binding
(B1/FR-D3a, T-02-02) — never a fresh identity guess — and refuses when no binding
is present. Opens a ``scans`` generation row, runs the Plan 01-02 pipeline through
the single writer, then completes the ``scans`` row and marks the drive
``scanned``. Emits a ``scan`` event (T-02-05).

Concurrency note: the ``scans`` row is committed before the writer thread starts,
and this (main) thread never touches the connection while the writer owns it —
the single-writer discipline is preserved.
"""

from __future__ import annotations

import contextlib
import json

import click

from .. import __version__, events
from ..catalog.writer import CatalogWriter
from ..scan import hasher, health, pipeline
from . import open_catalog, resolve_platform


def _latest_attach_session(conn, slug: str) -> dict:
    """Return the most recent attach session's detail (smart + waiver) for ``slug``.

    The ``--accept-risk`` waiver is session-scoped and event-logged (D-10): it
    lives on the latest ``attach`` event, so a fresh attach without the flag
    re-arms full monitoring automatically.
    """
    row = conn.execute(
        "SELECT detail FROM events WHERE kind='attach' AND subject=? ORDER BY id DESC LIMIT 1",
        (slug,),
    ).fetchone()
    if row is None or row[0] is None:
        return {}
    try:
        return json.loads(row[0])
    except (TypeError, ValueError):
        return {}


def run(config_path: str | None, slug: str) -> list[str]:
    cfg, conn = open_catalog(config_path)
    try:
        row = conn.execute(
            "SELECT id, device_id, mount_point, media_kind FROM drives WHERE slug=?",
            (slug,),
        ).fetchone()
        if row is None:
            raise click.ClickException(f"no registered drive with slug '{slug}'.")
        drive_id, device_id, mount_point, media_kind = row
        if not mount_point:
            raise click.ClickException(
                f"drive '{slug}' has no confirmed attachment binding — "
                f"run 'attach <path> --confirm {slug}' first (FR-D3a)."
            )

        # SMART prefail at attach gates scanning behind --accept-risk (FR-D5, D-10).
        session = _latest_attach_session(conn, slug)
        accept_risk = bool(session.get("accept_risk"))
        if health.smart_blocks_scan(session.get("smart", "")) and not accept_risk:
            raise click.ClickException(
                f"drive '{slug}' reported SMART PREFAIL at attach — scanning is "
                f"blocked. Re-attach with '--accept-risk' to waive for this session "
                f"(FR-D5/D-10)."
            )

        platform = resolve_platform()

        # Per-drive read-error/latency monitor (D-12: a fault halts only this
        # drive). A session waiver suppresses halts for this run (D-10).
        monitor = health.HealthMonitor(
            media_kind, cfg.health_profiles, accept_risk=accept_risk
        )

        # D-14 catalog-as-checkpoint resume: if an incomplete generation exists for
        # this drive (a prior scan killed/interrupted, left 'running'/'interrupted'),
        # CONTINUE it and skip the paths it already finished; otherwise open a NEW
        # generation and re-hash fully (genuine re-verification — never a silent
        # no-op, and there is no --rescan flag, D-14/R-OQ1).
        incomplete = conn.execute(
            "SELECT id FROM scans WHERE drive_id=? AND status IN ('running','interrupted') "
            "ORDER BY id DESC LIMIT 1",
            (drive_id,),
        ).fetchone()
        if incomplete is not None:
            scan_id = incomplete[0]
            resuming = True
            # The committed batch is the checkpoint: a path with a hash OR a recorded
            # error is finished for this generation and must not be re-read (R-OQ1).
            done = conn.execute(
                "SELECT path FROM files WHERE drive_id=? AND scan_id=? "
                "AND (hash IS NOT NULL OR error IS NOT NULL)",
                (drive_id, scan_id),
            ).fetchall()
            skip_paths = frozenset(r[0] for r in done)
            conn.execute("UPDATE scans SET status='running' WHERE id=?", (scan_id,))
            # FR-R2/FR-R4: the scan-open lifecycle transition is audited (dual-write
            # events row + JSONL line) atomically with reopening the generation.
            events.emit(
                conn,
                "scan-open",
                slug,
                {"scan_id": scan_id, "resumed": True, "skip_paths": len(skip_paths)},
            )
            conn.commit()
        else:
            started = events.utc_now()
            scan_id = conn.execute(
                "INSERT INTO scans (drive_id, started_at, status, tool_version) VALUES (?,?,?,?)",
                (drive_id, started, "running", __version__),
            ).lastrowid
            resuming = False
            skip_paths = frozenset()
            events.emit(
                conn,
                "scan-open",
                slug,
                {"scan_id": scan_id, "resumed": False},
            )
            conn.commit()

        cutoff = int(
            cfg.pipeline.get(
                "blake3_multithread_cutoff_bytes", hasher.DEFAULT_MULTITHREAD_CUTOFF_BYTES
            )
        )
        writer = CatalogWriter(
            conn,
            batch_rows=int(cfg.pipeline.get("batch_rows", 500)),
            batch_seconds=float(cfg.pipeline.get("batch_seconds", 5.0)),
        )
        # Inhibit system sleep for the (potentially weeks-long) scan (R-OQ4/NFR-9);
        # degrades to a no-op on any platform (or duck-typed adapter) without it.
        _inhibit = getattr(platform, "inhibit_sleep", None)
        sleep_guard = _inhibit() if _inhibit is not None else contextlib.nullcontext()
        with sleep_guard:
            writer.start()
            try:
                # Inner finally closes the writer (joins its thread) BEFORE the
                # outer handler touches conn, preserving single-writer discipline.
                try:
                    stats = pipeline.scan_drive(
                        writer,
                        drive_id=drive_id,
                        scan_id=scan_id,
                        root=mount_point,
                        platform=platform,
                        cutoff_bytes=cutoff,
                        health_monitor=monitor,
                        skip_paths=skip_paths,
                        progress=True,
                        drive_label=slug,
                    )
                finally:
                    writer.close()
            except Exception as exc:
                # Defense-in-depth (NFR-2, T-08-04): Task 1 already turns per-file
                # read errors into durable rows, so the pipeline should not raise —
                # but if any exception still escapes, the scans row must be left in a
                # RESUMABLE state, never stranded 'running' forever (which would make
                # an interrupted scan indistinguishable and un-continuable). Mark it
                # 'interrupted' with finished_at and surface the reason. (Translating
                # writer-death into a specific prompt failure is Plan 01-09's concern;
                # here we only guarantee the generation stays resumable.)
                with contextlib.suppress(Exception):
                    conn.execute(
                        "UPDATE scans SET status='interrupted', finished_at=? WHERE id=?",
                        (events.utc_now(), scan_id),
                    )
                    conn.commit()
                raise click.ClickException(
                    f"scan of '{slug}' was interrupted by an unexpected error "
                    f"({exc}); the generation is left resumable — re-run 'scan {slug}'."
                ) from exc

        finished = events.utc_now()
        scan_status = "halted-health" if stats.halted else "complete"
        conn.execute(
            "UPDATE scans SET finished_at=?, status=?, files_seen=?, bytes_hashed=?, errors=? "
            "WHERE id=?",
            (finished, scan_status, stats.files_seen, stats.bytes_hashed, stats.errors, scan_id),
        )
        if stats.halted:
            # A health fault: flag the physical device suspect and audit the halt.
            # The drive is NOT marked 'scanned' — the scan did not complete.
            conn.execute(
                "UPDATE devices SET health=?, updated_at=? WHERE id=?",
                ("suspect", finished, device_id),
            )
            events.emit(
                conn,
                "health-halt",
                slug,
                {
                    "scan_id": scan_id,
                    "reason": stats.halt_reason,
                    "profile": monitor.profile_name,
                    "files_seen": stats.files_seen,
                    "errors": stats.errors,
                },
            )
        else:
            conn.execute(
                "UPDATE drives SET status=?, updated_at=? WHERE id=?",
                ("scanned", finished, drive_id),
            )
        events.emit(
            conn,
            "scan",
            slug,
            {
                "scan_id": scan_id,
                "status": scan_status,
                "files_seen": stats.files_seen,
                "bytes_hashed": stats.bytes_hashed,
                "errors": stats.errors,
            },
        )
        conn.commit()

        if stats.halted:
            return [
                f"HALTED '{slug}' (health): {stats.halt_reason}. "
                f"{stats.files_seen} files seen before halt, {stats.errors} errors. "
                f"Drive flagged suspect; re-attach with '--accept-risk' to override."
            ]
        verb = "Resumed scan of" if resuming else "Scanned"
        skipped = (
            f", {stats.files_skipped} already-done skipped" if stats.files_skipped else ""
        )
        return [
            f"{verb} '{slug}': {stats.files_seen} files seen, "
            f"{stats.bytes_hashed} bytes hashed, {stats.errors} errors{skipped}."
        ]
    finally:
        conn.close()
