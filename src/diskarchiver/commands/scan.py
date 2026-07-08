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
from ..scan import exclude as exclude_mod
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


def run(config_path: str | None, slug: str, exclude: tuple[str, ...] = ()) -> list[str]:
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

        # Path-exclusion matcher (G1): CLI --exclude patterns EXTEND the
        # [scan].exclude config list and take precedence. A matched regular file
        # is enumerated + recorded as an explicit exclusion (hash NULL) but never
        # opened/hashed. None when neither source has patterns (no exclusion).
        config_patterns = list(cfg.scan.get("exclude", []))
        exclude_matcher = exclude_mod.compile_excludes(
            cli_patterns=list(exclude), config_patterns=config_patterns
        )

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
            # The committed batch is the checkpoint: a path with a hash, a recorded
            # error, OR an exclusion is finished for this generation and must not be
            # re-read (R-OQ1). An excluded row is done by construction — it was never
            # meant to be read — so it counts as done for the resume skip set (G1).
            done = conn.execute(
                "SELECT path FROM files WHERE drive_id=? AND scan_id=? "
                "AND (hash IS NOT NULL OR error IS NOT NULL OR excluded_reason IS NOT NULL)",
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
                        exclude=exclude_matcher,
                        progress=True,
                        drive_label=slug,
                    )
                finally:
                    writer.close()
            except Exception as exc:
                # NFR-2 completeness + liveness (T-09-01/T-09-02): the destination
                # catalog-write path can fail mid-scan (SQLITE_FULL / SQLITE_IOERR),
                # killing the writer thread. Task 1 makes that death fail FAST — the
                # captured write error is re-raised by ``submit()``/``close()`` instead
                # of hanging on a full queue — and it surfaces here. (Task 1 of Plan
                # 01-08 also turns per-file READ errors into durable rows, so a raise
                # here is a genuine escaping failure.) Either way the scans row must be
                # left in a RESUMABLE state, never stranded 'running' forever, and the
                # operator must see a clean error — not a raw sqlite3 traceback. The
                # already-hashed committed batches are valid checkpoints, so mark the
                # generation 'interrupted' with finished_at and record the reason in
                # the audit log (FR-R2 dual-write) so the failure is never silent.
                #
                # ``writer.close()`` in the inner finally can itself re-raise the
                # captured write error; that path also lands here and is translated to
                # the same ClickException, so a close-time raise never masks the failure
                # or escapes as a traceback.
                reason = str(exc) or exc.__class__.__name__
                with contextlib.suppress(Exception):
                    conn.execute(
                        "UPDATE scans SET status='interrupted', finished_at=? WHERE id=?",
                        (events.utc_now(), scan_id),
                    )
                    events.emit(
                        conn,
                        "scan-interrupted",
                        slug,
                        {
                            "scan_id": scan_id,
                            "reason": reason,
                            "error_type": exc.__class__.__name__,
                        },
                    )
                    conn.commit()
                raise click.ClickException(
                    f"scan of '{slug}' failed writing to the destination catalog "
                    f"({reason}); the generation is left resumable with its "
                    f"already-hashed rows intact — re-run 'scan {slug}'."
                ) from exc

        finished = events.utc_now()
        scan_status = "halted-health" if stats.halted else "complete"
        # Terminal completeness tallies (bytes_hashed, files_seen, errors) are ALL
        # derived from the COMMITTED truth for the generation, never the in-memory
        # ScanStats counters: those count only THIS run's work, so on a RESUMED scan
        # they under-count. bytes_hashed would miss pre-kill committed bytes; errors
        # would miss prior-run error files that are `skip_paths` members (hash NULL,
        # error set) and so are skipped BEFORE `stats.errors` increments (WR-02);
        # files_seen is likewise a this-run walk tally. Summing/counting the
        # generation's committed `files` rows makes the scans row, both audit events,
        # and the operator summary a SINGLE source of truth that agrees with the files
        # table — the machine-checkable G1 proof (mirrors 01-09's bytes_hashed fix;
        # closes WR-02). `stats.files_skipped` stays a genuine this-run resume
        # diagnostic and is intentionally kept from stats in the summary line.
        bytes_hashed, files_seen, errors, excluded = conn.execute(
            "SELECT COALESCE(SUM(size) FILTER (WHERE hash IS NOT NULL), 0), "
            "COUNT(*), "
            "COUNT(*) FILTER (WHERE error IS NOT NULL), "
            "COUNT(*) FILTER (WHERE excluded_reason IS NOT NULL) "
            "FROM files WHERE drive_id=? AND scan_id=?",
            (drive_id, scan_id),
        ).fetchone()
        conn.execute(
            "UPDATE scans SET finished_at=?, status=?, files_seen=?, bytes_hashed=?, errors=? "
            "WHERE id=?",
            (finished, scan_status, files_seen, bytes_hashed, errors, scan_id),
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
                    "files_seen": files_seen,
                    "errors": errors,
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
                "files_seen": files_seen,
                "bytes_hashed": bytes_hashed,
                "errors": errors,
            },
        )
        conn.commit()

        if stats.halted:
            return [
                f"HALTED '{slug}' (health): {stats.halt_reason}. "
                f"{files_seen} files seen before halt, {errors} errors. "
                f"Drive flagged suspect; re-attach with '--accept-risk' to override."
            ]
        verb = "Resumed scan of" if resuming else "Scanned"
        skipped = (
            f", {stats.files_skipped} already-done skipped" if stats.files_skipped else ""
        )
        return [
            f"{verb} '{slug}': {files_seen} files seen, "
            f"{bytes_hashed} bytes hashed, {errors} errors, "
            f"{excluded} excluded{skipped}."
        ]
    finally:
        conn.close()
