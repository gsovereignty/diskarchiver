"""``capture`` verb — fused scan+hash+tee+disposition into the CAS (D2-10/D2-12).

The campaign workhorse (§11.2.4): resolves the drive binding exactly like ``scan``
(FR-D3a), gates on SMART/``--accept-risk`` (FR-D5/D-10), then runs the fused
:func:`diskarchiver.scan.capture.capture_drive` pipeline through the ONE
``CatalogWriter``. In the single hash read it broadly tees keep-candidates to the
destination CAS and publishes each via the 02-09 ``finalize_published_temp``
protocol; after the walk it wires the Time Machine detector (02-07) and the
keep-dominance disposition composition (02-04), advances ``drives.status``
registered→scanned→classified with an FR-R4 event per transition (FR-D4/FR-R4),
and prints the FR-S9 per-scan summary (files, bytes, errors, novelty %, throughput)
from COMMITTED truth (never the in-run counters — WR-02).

With no reachable / preflight-passed destination (FR-I8) it degrades to INDEX-ONLY
(FR-I5): hash + catalog + disposition with NO CAS write, staying at ``classified``
and deferring the tee to a later ``ingest --pending`` (02-13). The generation is
catalog-as-checkpoint resumable (D-14) and a mid-run destination write failure is
left ``interrupted`` with a clean ClickException — never a stranded ``running`` or a
raw sqlite traceback.
"""

from __future__ import annotations

import contextlib
import json
import os

import click

from .. import __version__, events
from ..catalog.writer import CatalogWriter
from ..config import load_rule_pack
from ..disposition import rules as disposition_rules
from ..disposition.bundles import BundleConfig
from ..scan import capture, hasher, health
from . import open_catalog, resolve_platform
from .preflight_dest import latest_preflight_verdict


def _latest_attach_session(conn, slug: str) -> dict:
    """Return the latest attach session detail (smart + waiver) for ``slug``."""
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


def _resolve_mode(cfg, conn) -> tuple[bool, str | None, str | None]:
    """Decide FUSED vs INDEX-ONLY (FR-I5/FR-I8).

    Returns ``(fused, staging_root, reason)``. FUSED requires a configured
    destination that exists on disk AND a persisted ``preflight-dest`` verdict of
    ``pass`` for it (the FR-I8 gate refuses on fail OR absence). Otherwise capture
    degrades to index-only and ``reason`` explains why the tee was deferred.
    """
    dest = cfg.destination
    if not dest:
        return False, None, "no destination configured"
    dest_abs = os.path.abspath(dest)
    if not os.path.isdir(dest_abs):
        return False, None, f"destination '{dest}' is not reachable"
    verdict = latest_preflight_verdict(conn, dest_abs)
    if verdict.get("verdict") != "pass":
        return False, None, "destination preflight has not passed (run 'preflight-dest')"
    staging_root = os.path.join(dest_abs, "staging")
    os.makedirs(staging_root, exist_ok=True)
    return True, staging_root, None


def run(config_path: str | None, slug: str) -> list[str]:
    cfg, conn = open_catalog(config_path)
    try:
        row = conn.execute(
            "SELECT id, device_id, mount_point, media_kind, status FROM drives WHERE slug=?",
            (slug,),
        ).fetchone()
        if row is None:
            raise click.ClickException(f"no registered drive with slug '{slug}'.")
        drive_id, device_id, mount_point, media_kind, _status = row
        if not mount_point:
            raise click.ClickException(
                f"drive '{slug}' has no confirmed attachment binding — "
                f"run 'attach <path> --confirm {slug}' first (FR-D3a)."
            )

        # SMART prefail gate (FR-D5/D-10), identical to scan.
        session = _latest_attach_session(conn, slug)
        accept_risk = bool(session.get("accept_risk"))
        if health.smart_blocks_scan(session.get("smart", "")) and not accept_risk:
            raise click.ClickException(
                f"drive '{slug}' reported SMART PREFAIL at attach — capture is "
                f"blocked. Re-attach with '--accept-risk' to waive for this session "
                f"(FR-D5/D-10)."
            )

        platform = resolve_platform()
        monitor = health.HealthMonitor(
            media_kind, cfg.health_profiles, accept_risk=accept_risk
        )

        fused, staging_root, defer_reason = _resolve_mode(cfg, conn)

        # Load the disposition/detection rule packs (fail-closed, T-02-01).
        junk_pack = load_rule_pack("junk")
        junk_rules = junk_pack.sections
        sensitive_config = load_rule_pack("sensitive").sections.get("sensitive")
        bundle_config = BundleConfig.from_sections(load_rule_pack("bundles").sections)

        cas_store = None
        publish_slots = None
        if fused:
            from ..cas import store as cas_store_mod
            from ..cas import tee as cas_tee_mod

            cas_store = cas_store_mod
            # One bounded destination-write budget shared by all concurrent drives
            # (§11.1): sized to destination bandwidth, NOT to drive count (Q-28).
            max_in_flight = cas_tee_mod.DEFAULT_MAX_WORKERS * 2
            import threading

            publish_slots = threading.BoundedSemaphore(max_in_flight)

        # D-14 catalog-as-checkpoint resume (shared with scan; capture reuses the
        # scans generation table).
        incomplete = conn.execute(
            "SELECT id FROM scans WHERE drive_id=? AND status IN ('running','interrupted') "
            "ORDER BY id DESC LIMIT 1",
            (drive_id,),
        ).fetchone()
        if incomplete is not None:
            scan_id = incomplete[0]
            resuming = True
            done = conn.execute(
                "SELECT path FROM files WHERE drive_id=? AND scan_id=? "
                "AND (hash IS NOT NULL OR error IS NOT NULL)",
                (drive_id, scan_id),
            ).fetchall()
            skip_paths = frozenset(r[0] for r in done)
            conn.execute("UPDATE scans SET status='running' WHERE id=?", (scan_id,))
            events.emit(
                conn,
                "capture-open",
                slug,
                {
                    "scan_id": scan_id,
                    "resumed": True,
                    "skip_paths": len(skip_paths),
                    "mode": "fused" if fused else "index-only",
                },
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
                "capture-open",
                slug,
                {
                    "scan_id": scan_id,
                    "resumed": False,
                    "mode": "fused" if fused else "index-only",
                },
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
        _inhibit = getattr(platform, "inhibit_sleep", None)
        sleep_guard = _inhibit() if _inhibit is not None else contextlib.nullcontext()
        with sleep_guard:
            writer.start()
            try:
                try:
                    stats = capture.capture_drive(
                        writer,
                        drive_id=drive_id,
                        scan_id=scan_id,
                        root=mount_point,
                        platform=platform,
                        cas_store=cas_store,
                        staging_root=staging_root,
                        junk_rules=junk_rules,
                        sensitive_config=sensitive_config,
                        bundle_config=bundle_config,
                        publish_slots=publish_slots,
                        cutoff_bytes=cutoff,
                        health_monitor=monitor,
                        skip_paths=skip_paths,
                        progress=True,
                        drive_label=slug,
                    )
                finally:
                    writer.close()
            except Exception as exc:
                reason = str(exc) or exc.__class__.__name__
                with contextlib.suppress(Exception):
                    conn.execute(
                        "UPDATE scans SET status='interrupted', finished_at=? WHERE id=?",
                        (events.utc_now(), scan_id),
                    )
                    events.emit(
                        conn,
                        "capture-interrupted",
                        slug,
                        {
                            "scan_id": scan_id,
                            "reason": reason,
                            "error_type": exc.__class__.__name__,
                        },
                    )
                    conn.commit()
                raise click.ClickException(
                    f"capture of '{slug}' failed writing to the destination "
                    f"({reason}); the generation is left resumable with its "
                    f"already-committed rows intact — re-run 'capture {slug}'."
                ) from exc

        finished = events.utc_now()
        capture_status = "halted-health" if stats.halted else "complete"
        # Terminal tallies derived from COMMITTED truth (WR-02), never in-run counters.
        bytes_hashed, files_seen, errors = conn.execute(
            "SELECT COALESCE(SUM(size) FILTER (WHERE hash IS NOT NULL), 0), "
            "COUNT(*), "
            "COUNT(*) FILTER (WHERE error IS NOT NULL) "
            "FROM files WHERE drive_id=? AND scan_id=?",
            (drive_id, scan_id),
        ).fetchone()
        conn.execute(
            "UPDATE scans SET finished_at=?, status=?, files_seen=?, bytes_hashed=?, errors=? "
            "WHERE id=?",
            (finished, capture_status, files_seen, bytes_hashed, errors, scan_id),
        )

        if stats.halted:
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
            conn.commit()
            return [
                f"HALTED '{slug}' (health): {stats.halt_reason}. "
                f"{files_seen} files seen before halt, {errors} errors. "
                f"Drive flagged suspect; re-attach with '--accept-risk' to override."
            ]

        # Novelty (FR-S9) from the committed dedup view, never an in-run counter.
        nov = conn.execute(
            "SELECT COALESCE(objects_total,0), COALESCE(bytes_total,0), "
            "COALESCE(objects_novel,0), COALESCE(bytes_novel,0) "
            "FROM v_drive_novelty WHERE drive_id=?",
            (drive_id,),
        ).fetchone()
        objects_total, bytes_total, objects_novel, bytes_novel = nov or (0, 0, 0, 0)
        novelty_pct = (100.0 * bytes_novel / bytes_total) if bytes_total else 0.0

        # ── registered → scanned (FR-D4/FR-R4) ─────────────────────────────────
        conn.execute(
            "UPDATE drives SET status=?, updated_at=? WHERE id=?",
            ("scanned", finished, drive_id),
        )
        events.emit(
            conn,
            "capture",
            slug,
            {
                "scan_id": scan_id,
                "status": capture_status,
                "mode": "fused" if fused else "index-only",
                "files_seen": files_seen,
                "bytes_hashed": bytes_hashed,
                "errors": errors,
                "objects_staged": stats.objects_staged,
            },
        )
        conn.commit()

        # ── Time Machine detection (02-07) — macOS-attach-only; guarded so a
        #    non-TM test/platform is a clean no-op. ───────────────────────────────
        if getattr(platform, "is_time_machine_volume", None) is not None:
            from ..disposition import timemachine

            tm_writer = CatalogWriter(
                conn,
                batch_rows=int(cfg.pipeline.get("batch_rows", 500)),
                batch_seconds=float(cfg.pipeline.get("batch_seconds", 5.0)),
            )
            tm_writer.start()
            try:
                timemachine.detect_time_machine(
                    tm_writer, conn, drive_id=drive_id, mount=mount_point, platform=platform
                )
            finally:
                tm_writer.close()
            conn.commit()

        # ── keep-dominance disposition composition (02-04), then scanned →
        #    classified (FR-D4/FR-R4). Both fused and index-only resolve disposition
        #    and reach `classified`; NEITHER advances to `ingested` here (that is
        #    02-13's ingest pass, FR-I5). ─────────────────────────────────────────
        disp_writer = CatalogWriter(
            conn,
            batch_rows=int(cfg.pipeline.get("batch_rows", 500)),
            batch_seconds=float(cfg.pipeline.get("batch_seconds", 5.0)),
        )
        disp_writer.start()
        try:
            classified_count = disposition_rules.compose_object_dispositions(
                conn, disp_writer, drive_id, junk_rules
            )
        finally:
            disp_writer.close()

        classified_at = events.utc_now()
        conn.execute(
            "UPDATE drives SET status=?, updated_at=? WHERE id=?",
            ("classified", classified_at, drive_id),
        )
        events.emit(
            conn,
            "capture-classified",
            slug,
            {"scan_id": scan_id, "objects_classified": classified_count},
        )
        conn.commit()

        # ── FR-S9 per-scan summary ─────────────────────────────────────────────
        elapsed = _generation_elapsed(conn, scan_id)
        mib_s = (bytes_hashed / elapsed / (1024 * 1024)) if elapsed > 0 else 0.0
        verb = "Resumed capture of" if resuming else "Captured"
        mode_label = "fused" if fused else "index-only"
        lines = [
            f"{verb} '{slug}' [{mode_label}]: {files_seen} files, {bytes_hashed} bytes "
            f"hashed ({mib_s:.1f} MiB/s), {errors} errors, "
            f"{novelty_pct:.1f}% novel bytes, {stats.objects_staged} objects staged."
        ]
        if not fused:
            lines.append(
                f"  Destination unavailable ({defer_reason}); teeing deferred to "
                f"'ingest --pending {slug}' (FR-I5). Status held at 'classified'."
            )
        return lines
    finally:
        conn.close()


def _generation_elapsed(conn, scan_id: int) -> float:
    """Elapsed wall-clock seconds for the generation (throughput denominator)."""
    row = conn.execute(
        "SELECT started_at, finished_at FROM scans WHERE id=?", (scan_id,)
    ).fetchone()
    if not row or not row[0] or not row[1]:
        return 0.0
    from datetime import datetime

    fmt = "%Y-%m-%dT%H:%M:%SZ"
    try:
        start = datetime.strptime(row[0], fmt)
        end = datetime.strptime(row[1], fmt)
    except ValueError:
        return 0.0
    return max((end - start).total_seconds(), 0.0)
