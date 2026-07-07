"""``ingest`` verb — the separate disposition-gated CAS staging pass (DD-2, §8.3).

``ingest <slug>`` copies the approved keep set into the content-addressed store on
the destination with write-path verification (fsync + re-hash-from-destination via
02-09 :func:`cas.store.stage_object`), runs the interactive Gate-1 skip-manifest
approval (02-10), reconciles teed-then-skipped objects (02-09
:func:`cas.cleanup.auto_clean_teed_then_skipped`), and advances ``drives.status``
``classified``→``ingested`` — but ONLY when zero disposition-keep objects on the
drive remain ``pending`` (FR-I2/FR-D4). The moment a drive reaches ``ingested`` it
fires the 02-11 crash-safe catalog snapshot (``trigger="drive-ingested"``, D2-21).

``ingest --pending`` (no slug) completes deferred copies (FR-I5) as a PURE catalog
query (§11.1): every re-attached, reachable drive that still has keep∧pending
objects — no persisted queue, no extra state, so it is inherently resume- and
re-attach-correct.

G1-critical invariants (D2-13/WR-02):
  * the staged-keep tally is DERIVED FROM COMMITTED ``objects.state`` (never an
    in-memory counter), so a kill-9 mid-ingest resumes with a tally that matches
    the objects table;
  * a partial/torn CAS copy is NEVER recorded ``staged`` — the state flip happens
    strictly AFTER ``stage_object`` re-hashes from the destination (FR-I4);
  * teed-then-skipped objects are auto-cleaned from the CAS and never counted;
  * sensitive / Time Machine objects are force-kept (never skip-manifested).

``cli.py`` (owned by 02-02) already delegates ``impl.run(config_path, slug,
pending)`` — this module owns only ``run`` (and adds no ``cli.py`` change).
"""

from __future__ import annotations

import contextlib
import os
import sys

import click

from .. import events
from ..cas import cleanup as cas_cleanup
from ..cas import store as cas_store
from ..catalog.writer import CatalogWriter
from ..disposition import manifest
from . import open_catalog
from .preflight_dest import latest_preflight_verdict

# ── keep-set derivation (committed truth) ────────────────────────────────────
#
# The keep-dominance SKIP-disposed set is the single source of truth shared with
# the 02-09 teed-then-skipped auto-clean + staged-keep tally: an object resolves to
# skip ONLY when it has an explicit skip disposition, no keep disposition, and is
# neither sensitive nor a Time Machine member (the D2-04 rescues). We reference the
# exact same SQL so the ingest keep-set, the advance gate, and the cleanup tally can
# never drift apart (a divergence would retire a drive on a false proof — G1).
_SKIP_DISPOSED = cas_cleanup._SKIP_DISPOSED_SQL

# One readable source sighting per keep∧pending object sighted on the drive.
# Keep = NOT skip-disposed (default-keep objects with no classification stay keep,
# G1-safe). state='pending' is the never-stage-known short-circuit (§11.2.1):
# objects already 'staged'/'archived' are excluded. The source path is drive-
# relative (recorded against the scan root); the caller joins it under mount_point.
_KEEP_PENDING_ON_DRIVE_SQL = (
    "SELECT o.hash, MIN(f.path) AS src_rel "
    "FROM objects o "
    "JOIN files f ON f.hash = o.hash AND f.drive_id = ? "
    "  AND f.error IS NULL AND f.hash IS NOT NULL AND f.missing_since_scan_id IS NULL "
    "WHERE o.state = 'pending' "
    "  AND o.hash NOT IN (" + _SKIP_DISPOSED + ") "
    "GROUP BY o.hash"
)

# Distinct keep object hashes sighted on the drive (the tally/gate universe).
_KEEP_ON_DRIVE_SUBQUERY = (
    "SELECT DISTINCT f.hash FROM files f "
    "WHERE f.drive_id = ? AND f.hash IS NOT NULL AND f.missing_since_scan_id IS NULL "
    "  AND f.hash NOT IN (" + _SKIP_DISPOSED + ")"
)

# Staged-keep tally (D2-13): keep objects on the drive whose COMMITTED state is
# staged/archived. NEVER an in-memory counter — so a resume recomputes it exactly.
_STAGED_KEEP_COUNT_SQL = (
    "SELECT COUNT(*) FROM objects "
    "WHERE state IN ('staged','archived') AND hash IN (" + _KEEP_ON_DRIVE_SUBQUERY + ")"
)

# Remaining-pending keeps (the FR-I2 advance gate): advance only when this is 0.
_PENDING_KEEP_COUNT_SQL = (
    "SELECT COUNT(*) FROM objects "
    "WHERE state = 'pending' AND hash IN (" + _KEEP_ON_DRIVE_SUBQUERY + ")"
)

# Flip pending→staged strictly AFTER a verified publish (partial never staged).
_MARK_STAGED_SQL = "UPDATE objects SET state='staged', staged_at=? WHERE hash=? AND state='pending'"

# Objects sighted on the drive that lack ANY resolved disposition (precheck, FR-I1).
_UNDISPOSED_COUNT_SQL = (
    "SELECT COUNT(*) FROM ("
    " SELECT DISTINCT f.hash FROM files f "
    " WHERE f.drive_id = ? AND f.hash IS NOT NULL AND f.missing_since_scan_id IS NULL "
    "   AND NOT EXISTS ("
    "     SELECT 1 FROM classifications c WHERE c.hash = f.hash AND c.stage = 'disposition'"
    "   ))"
)

# The FR-I5 deferred queue as a PURE catalog query (§11.1): every drive with a
# confirmed binding that still has a keep∧pending object sighted on it. No table,
# no file, no in-memory queue — recomputed on every invocation.
_DEFERRED_DRIVES_SQL = (
    "SELECT DISTINCT d.id, d.slug, d.mount_point "
    "FROM drives d "
    "JOIN files f ON f.drive_id = d.id "
    "JOIN objects o ON o.hash = f.hash "
    "WHERE d.mount_point IS NOT NULL AND d.mount_point <> '' "
    "  AND o.state = 'pending' "
    "  AND f.hash IS NOT NULL AND f.error IS NULL AND f.missing_since_scan_id IS NULL "
    "  AND o.hash NOT IN (" + _SKIP_DISPOSED + ") "
    "ORDER BY d.id"
)


def _resolve_destination(cfg, conn) -> tuple[str, str | None, str | None, str | None]:
    """Decide the destination state for ingest (FR-I5/FR-I7/FR-I8).

    Returns ``(state, staging_root, dest_dir, message)`` where ``state`` is:
      * ``"ready"``    — destination configured, reachable, preflight passed;
      * ``"deferred"`` — no destination configured or it is not reachable → graceful
        degrade (FR-I5: a later ``ingest --pending`` on re-attach completes it);
      * ``"refuse"``   — destination reachable but its latest ``preflight-dest``
        verdict is not ``pass`` (fail OR absent) → hard refuse (FR-I7 gates ingest).
    """
    dest = cfg.destination
    if not dest:
        return "deferred", None, None, "no destination configured"
    dest_abs = os.path.abspath(dest)
    if not os.path.isdir(dest_abs):
        return "deferred", None, None, f"destination '{dest}' is not reachable"
    verdict = latest_preflight_verdict(conn, dest_abs)
    if verdict.get("verdict") != "pass":
        return "refuse", None, None, "destination preflight has not passed"
    staging_root = os.path.join(dest_abs, "staging")
    os.makedirs(staging_root, exist_ok=True)
    return "ready", staging_root, dest_abs, None


def _require_disposition_resolved(conn, drive_id: int, slug: str) -> None:
    """Refuse ingest until every sighted object has a resolved disposition (FR-I1)."""
    (undisposed,) = conn.execute(_UNDISPOSED_COUNT_SQL, (drive_id,)).fetchone()
    if undisposed:
        raise click.ClickException(
            f"drive '{slug}' has {undisposed} object(s) without a resolved disposition — "
            f"run 'capture {slug}' (or scan + classify) before ingest (FR-I1)."
        )


def _gate1_approval(conn, drive_id: int, slug: str, *, interactive: bool) -> list[str]:
    """Render the Gate-1 skip manifest and (interactively, on a TTY) approve it.

    The complete never-truncated manifest is always written + its path printed
    (D2-17). When ``interactive`` and stdin is a TTY, offers the D2-18 bulk
    ``--all`` approve of every top-level proposed-skip group; each verdict is an
    atomic ``record_decision`` + ``materialize_skips`` + FR-R4 event via the 02-10
    approve path. In a non-TTY run (tests / batch ``--pending``) the proposed skips
    are left for a later explicit ``approve`` — they are already excluded from the
    keep-set (skip-dominant), so staging correctness does not depend on approval.
    """
    lines = list(manifest.render(conn, drive_id, slug))
    if not (interactive and sys.stdin.isatty()):
        return lines
    from . import approve  # local import avoids any command-package import cycle

    groups = approve._top_level_groups(conn, drive_id)
    if not groups:
        return lines
    if click.confirm(
        f"Approve all {len(groups)} proposed top-level skip group(s) for '{slug}'?",
        default=False,
    ):
        for top, reason, group in groups:
            approve._decision(conn, slug, drive_id, top, reason, group, defer=False)
        lines.append(f"Gate-1: approved {len(groups)} top-level skip group(s) for '{slug}'.")
    else:
        lines.append(
            f"Gate-1: skips left proposed for '{slug}' — approve later with "
            f"'approve {slug} --all' or 'approve {slug}:<dir>'."
        )
    return lines


def _stage_keep_set(
    conn, cfg, drive_id: int, slug: str, mount_point: str, staging_root: str
) -> int:
    """Copy every keep∧pending object sighted on the drive into the CAS (FR-I1).

    Each object is staged through the 02-09 write-path (``stage_object`` copies the
    source read-only, fsyncs, re-hashes FROM the destination, atomic-renames), and
    ``objects.state`` flips ``pending``→``staged`` via the ONE ``CatalogWriter``
    STRICTLY after a verified publish — a torn copy is never recorded ``staged``
    (FR-I4). A typed :class:`cas.store.IntegrityError` (or an unreadable source)
    leaves the object ``pending`` and continues, so the drive stays resumable and
    the FR-I2 advance gate keeps it ``classified``. Any destination catalog-write
    failure (the writer thread dying) surfaces as a clean, resumable
    ``ClickException`` — never a raw sqlite traceback. Returns the count of
    keep∧pending objects considered this pass.
    """
    rows = conn.execute(_KEEP_PENDING_ON_DRIVE_SQL, (drive_id,)).fetchall()
    staged_at = events.utc_now()
    writer = CatalogWriter(
        conn,
        batch_rows=int(cfg.pipeline.get("batch_rows", 500)),
        batch_seconds=float(cfg.pipeline.get("batch_seconds", 5.0)),
    )
    writer.start()
    try:
        # Inner finally closes the writer (draining its committed checkpoint) BEFORE
        # the outer handler touches conn — the single-writer discipline (scan.py).
        try:
            for h, src_rel in rows:
                digest = bytes(h)
                src_abs = os.path.join(mount_point, src_rel)
                try:
                    cas_store.stage_object(src_abs, staging_root, digest)
                except (cas_store.IntegrityError, OSError):
                    # A partial/unreadable object is NEVER recorded staged (FR-I4):
                    # leave it pending so a later ingest / ingest --pending retries.
                    continue
                writer.submit(_MARK_STAGED_SQL, [(staged_at, digest)])
        finally:
            writer.close()
    except Exception as exc:  # destination catalog-write failure → fail-resumable
        reason = str(exc) or exc.__class__.__name__
        with contextlib.suppress(Exception):
            events.emit(
                conn,
                "ingest-interrupted",
                slug,
                {"reason": reason, "error_type": exc.__class__.__name__},
            )
            conn.commit()
        raise click.ClickException(
            f"ingest of '{slug}' failed writing to the destination catalog ({reason}); "
            f"objects already staged are committed, the rest stay pending — "
            f"re-run 'ingest {slug}'."
        ) from exc
    return len(rows)


def _finalize_drive(conn, cfg, drive_id: int, slug: str, dest_dir: str) -> list[str]:
    """Committed-truth tally + FR-I2 advance gate + D2-21 drive-ingested snapshot.

    The staged-keep tally and the remaining-pending gate are both read from
    COMMITTED ``objects.state`` (D2-13/WR-02). The drive advances
    ``classified``→``ingested`` ONLY when zero keeps remain pending; on that advance
    (and only then) the 02-11 ``snapshot_catalog(..., trigger="drive-ingested")``
    publishes a verified catalog copy to the destination. A snapshot failure is a
    warning — it never reverts the already-committed ``ingested`` advance (the
    snapshot is a durability convenience per D2-21, not a gate).
    """
    (status,) = conn.execute("SELECT status FROM drives WHERE id=?", (drive_id,)).fetchone()
    (staged,) = conn.execute(_STAGED_KEEP_COUNT_SQL, (drive_id,)).fetchone()
    (remaining,) = conn.execute(_PENDING_KEEP_COUNT_SQL, (drive_id,)).fetchone()

    advanced = remaining == 0 and status == "classified"
    if advanced:
        conn.execute(
            "UPDATE drives SET status='ingested', updated_at=? WHERE id=?",
            (events.utc_now(), drive_id),
        )
    events.emit(
        conn,
        "ingest",
        slug,
        {
            "staged_keep": int(staged),
            "remaining_pending": int(remaining),
            "advanced": advanced,
            "status": "ingested" if advanced else status,
        },
    )
    conn.commit()

    snapshot_line: str | None = None
    if advanced:
        # 02-11 owns the crash-safe mechanism + its own FR-R4 `snapshot` event;
        # ingest owns ONLY this call site (D2-21 auto-trigger).
        from .. import snapshot as snapshot_mod

        try:
            snapshot_mod.snapshot_catalog(
                cfg.catalog_path, dest_dir, trigger="drive-ingested", conn=conn
            )
            snapshot_line = f"  Published drive-ingested catalog snapshot to {dest_dir}."
        except Exception as exc:  # never revert the committed advance (D2-21)
            snapshot_line = (
                f"  WARNING: drive-ingested snapshot failed ({exc}); the 'ingested' "
                f"advance stands and the prior good snapshot is intact."
            )

    if advanced:
        head = (
            f"Ingested '{slug}': {int(staged)} keep object(s) staged in the CAS; "
            f"drive advanced classified→ingested (FR-I2/FR-D4)."
        )
    else:
        head = (
            f"Ingest of '{slug}' incomplete: {int(staged)} keep object(s) staged, "
            f"{int(remaining)} still pending — status held at 'classified' for a "
            f"later 'ingest --pending' (FR-I2)."
        )
    lines = [head]
    if snapshot_line is not None:
        lines.append(snapshot_line)
    return lines


def _ingest_drive(
    conn, cfg, drive_id: int, slug: str, mount_point: str, staging_root: str, dest_dir: str,
    *, interactive: bool,
) -> list[str]:
    """One drive's full ingest: precheck → Gate-1 → teed-then-skipped → stage → gate.

    Shared by ``ingest <slug>`` and ``ingest --pending`` so both take the identical
    write-path, committed-truth tally, advance gate, and drive-ingested snapshot.
    """
    _require_disposition_resolved(conn, drive_id, slug)
    lines = _gate1_approval(conn, drive_id, slug, interactive=interactive)
    # Teed-then-skipped reconciliation (D2-13): reclaim CAS bytes for objects broad-
    # teed by capture whose final verdict is skip, resetting them to pending so they
    # are neither staged nor counted. Runs BEFORE staging (its own committed writes).
    cas_cleanup.auto_clean_teed_then_skipped(conn, staging_root)
    _stage_keep_set(conn, cfg, drive_id, slug, mount_point, staging_root)
    lines += _finalize_drive(conn, cfg, drive_id, slug, dest_dir)
    return lines


def _run_pending(conn, cfg) -> list[str]:
    """FR-I5 deferred completion: stage every re-attached drive's keep∧pending set.

    The deferred set is a PURE catalog query (§11.1) — no persisted queue. Each
    reachable drive is ingested through the SAME helper as ``ingest <slug>`` (same
    write-path, advance gate, and drive-ingested snapshot).
    """
    state, staging_root, dest_dir, message = _resolve_destination(cfg, conn)
    if state == "refuse":
        raise click.ClickException(
            f"ingest --pending refused: {message}. Run 'preflight-dest' first (FR-I7)."
        )
    if state == "deferred":
        events.emit(conn, "ingest-deferred", "*", {"reason": message})
        conn.commit()
        return [f"ingest --pending: nothing completed — {message} (FR-I5)."]

    candidates = conn.execute(_DEFERRED_DRIVES_SQL).fetchall()
    reachable = [
        (int(did), slug, mp)
        for did, slug, mp in candidates
        if mp and os.path.isdir(mp)
    ]
    if not reachable:
        return [
            "ingest --pending: no re-attached, reachable drive has deferred keep "
            "copies to complete (FR-I5)."
        ]
    lines: list[str] = []
    for did, slug, mp in reachable:
        lines += _ingest_drive(
            conn, cfg, did, slug, mp, staging_root, dest_dir, interactive=False
        )
    return lines


def run(config_path: str | None, slug: str | None, pending: bool = False) -> list[str]:
    """Stage the keep set into the CAS; ``--pending`` drains deferred copies (FR-I5)."""
    cfg, conn = open_catalog(config_path)
    try:
        if pending:
            return _run_pending(conn, cfg)

        if not slug:
            raise click.ClickException(
                "ingest requires a <slug> (or use 'ingest --pending' for deferred copies)."
            )
        row = conn.execute(
            "SELECT id, mount_point, status FROM drives WHERE slug=?", (slug,)
        ).fetchone()
        if row is None:
            raise click.ClickException(f"no registered drive with slug '{slug}'.")
        drive_id, mount_point, _status = row
        if not mount_point:
            raise click.ClickException(
                f"drive '{slug}' has no confirmed attachment binding — "
                f"run 'attach <path> --confirm {slug}' first (FR-D3a)."
            )

        state, staging_root, dest_dir, message = _resolve_destination(cfg, conn)
        if state == "refuse":
            raise click.ClickException(
                f"ingest of '{slug}' refused: {message}. Run 'preflight-dest' first (FR-I7)."
            )
        if state == "deferred":
            # FR-I5 graceful degrade: no error, status stays 'classified', deferred.
            events.emit(conn, "ingest-deferred", slug, {"reason": message})
            conn.commit()
            return [
                f"Ingest of '{slug}' deferred: {message}. Re-run 'ingest --pending' "
                f"once the destination is attached (FR-I5); status held at 'classified'."
            ]

        return _ingest_drive(
            conn, cfg, drive_id, slug, mount_point, staging_root, dest_dir, interactive=True
        )
    finally:
        conn.close()
