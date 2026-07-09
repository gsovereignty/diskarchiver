"""``classify`` verb — Tier-1 placement run + FR-C2 coverage / D3-12 taxonomy-fit.

Two modes on a single verb (later plans extend THIS module with ``--tier2`` /
``--pilot`` / ``--vision``; no new ``cli.py`` verbs for those):

  * ``classify <slug> --tier1`` — resolve the bound drive, run the deterministic
    Tier-1 placement engine (``classify/placement_rules.place_objects_tier1``),
    emit a ``classify-tier1`` audit event, commit, and report how many of that
    drive's keep objects were placed vs. left as the Tier-2 remainder. Placement
    is per *unique object* (dedup), so the engine runs catalog-wide and is
    idempotent; the slug validates the drive and scopes the summary.
  * ``classify --coverage`` — read-only report: the FR-C2 ≥80% coverage figure
    (``coverage.tier1_coverage``) and the D3-12 taxonomy-fit report
    (``coverage.taxonomy_fit_report``), as an aligned table or ``--json``.

Presentation only for ``--coverage`` (queries live in ``classify/coverage.py``);
the Tier-1 mode is the mutating verb shape from ``approve.py`` (open_catalog →
single-writer run → ``events.emit`` + ``conn.commit`` → close).
"""

from __future__ import annotations

import json
import sqlite3

import click

from .. import config as config_mod
from .. import events, llm
from ..catalog import db
from ..catalog.writer import CatalogWriter
from ..classify import coverage as coverage_mod
from ..classify import placement_rules
from ..classify import tier2 as tier2_mod
from ..disposition import rules as disposition_rules
from ..feedback import miner as miner_mod
from ..vision import classify as vision_mod
from ..vision import thumbnails
from . import open_catalog

# Live keep objects on a drive that still need a Tier-1 placement (skip-approved
# objects need none, so they are excluded from the denominator/remainder).
_DRIVE_KEEP_FILTER = (
    "f.drive_id=? AND f.hash IS NOT NULL AND f.missing_since_scan_id IS NULL "
    "AND NOT EXISTS ("
    "  SELECT 1 FROM classifications c "
    "  WHERE c.hash=f.hash AND c.stage='disposition' "
    "    AND c.category LIKE 'skip:%' AND c.status='approved')"
)

_DRIVE_CANDIDATES_SQL = (
    "SELECT COUNT(*) FROM (SELECT DISTINCT f.hash FROM files f WHERE " + _DRIVE_KEEP_FILTER + ")"
)

_DRIVE_PLACED_SQL = (
    "SELECT COUNT(*) FROM (SELECT DISTINCT f.hash FROM files f WHERE "
    + _DRIVE_KEEP_FILTER
    + " AND EXISTS ("
    "  SELECT 1 FROM classifications p "
    "  WHERE p.hash=f.hash AND p.stage='placement' AND p.tier='rule'))"
)


def _resolve_drive(conn: sqlite3.Connection, slug: str) -> int:
    """Return the drive id for ``slug`` or raise a clean ClickException (M0 shape)."""
    row = conn.execute("SELECT id FROM drives WHERE slug=?", (slug,)).fetchone()
    if row is None:
        raise click.ClickException(f"no registered drive with slug '{slug}'.")
    return int(row[0])


def _table(headers: tuple[str, ...], rows: list[tuple[str, ...]]) -> list[str]:
    """Render a plain aligned table (the ``dupes._table`` computed-width idiom)."""
    grid = [headers, *rows]
    widths = [max(len(r[i]) for r in grid) for i in range(len(headers))]
    return ["  ".join(r[i].ljust(widths[i]) for i in range(len(headers))) for r in grid]


def _run_tier1(config_path: str | None, slug: str) -> list[str]:
    """Run Tier-1 placement and report this drive's placed vs. Tier-2 remainder."""
    cfg, conn = open_catalog(config_path)
    try:
        drive_id = _resolve_drive(conn, slug)
        categories = config_mod.load_rule_pack("categories").sections

        writer = CatalogWriter(conn)
        writer.start()
        try:
            placed_total = placement_rules.place_objects_tier1(conn, writer, categories)
        finally:
            writer.close()
        # Command-level audit event, atomic with the placement commit (writer idle now).
        events.emit(conn, "classify-tier1", slug, {"placed_total": placed_total})
        conn.commit()

        (candidates,) = conn.execute(_DRIVE_CANDIDATES_SQL, (drive_id,)).fetchone()
        (placed,) = conn.execute(_DRIVE_PLACED_SQL, (drive_id,)).fetchone()
        candidates = int(candidates)
        placed = int(placed)
        remainder = candidates - placed
        return [
            f"Tier-1 placement on '{slug}': {placed} of {candidates} keep object(s) "
            f"placed by rule, {remainder} left as the Tier-2 remainder "
            f"({placed_total} unique object(s) placed catalog-wide)."
        ]
    finally:
        conn.close()


def _run_disposition(config_path: str | None, slug: str) -> list[str]:
    """Compose rule dispositions for an already-scanned drive — NO source re-read.

    Runs the same keep-dominance composition ``capture`` runs after its walk
    (``disposition.rules.compose_object_dispositions``, capture.py:339): it reads
    committed ``files`` rows, backfills the ``objects`` layer, and writes one
    ``proposed`` ``stage='disposition' tier='rule'`` verdict per unique object. This
    gives a drive scanned with ``scan`` (walk+hash only) — or one whose ``capture``
    health-halted before the disposition step — its per-object keep/skip verdicts
    with no re-hash of the source drive. Idempotent; the run is catalog-wide per
    unique object (like ``--tier1``), the slug validates/scopes the drive.
    """
    cfg, conn = open_catalog(config_path)
    try:
        drive_id = _resolve_drive(conn, slug)
        junk_rules = config_mod.load_rule_pack("junk").sections

        writer = CatalogWriter(conn)
        writer.start()
        try:
            classified = disposition_rules.compose_object_dispositions(
                conn, writer, drive_id, junk_rules
            )
        finally:
            writer.close()
        # Command-level audit event, atomic with the disposition commit (writer idle).
        events.emit(conn, "classify-disposition", slug, {"objects_classified": classified})
        conn.commit()
        return [
            f"Disposition on '{slug}': {classified} object(s) classified by "
            f"keep-dominance rule (objects backfilled from hashed files; no re-walk)."
        ]
    finally:
        conn.close()


def _run_tier2(
    config_path: str | None, slug: str, *, use_feedback: bool = False, limit: int | None = None
) -> list[str]:
    """Run the full Tier-2 pass (disposition trees + placement remainder) for a drive.

    Resolves the bound drive (the run is catalog-wide per unique object, like
    ``--tier1``; the slug validates/scopes), selects the config-driven provider
    (``llm.get_provider`` — local-only guard, no ``if model==`` branch), runs both
    Tier-2 stages (idempotent + resumable, committing per batch), then emits a
    run-level ``classify-tier2`` audit event.

    With ``use_feedback`` the FR-C7 loop is closed: mined few-shot exemplars from
    prior human corrections (``feedback.miner.mine_corrections`` — read-only,
    deterministic) are injected as ADDITIVE context into every batch prompt. They
    hash into ``prompt_version``/``input_digest`` so provenance stays auditable
    (FR-C5), and candidate RULES remain human-approved-only (§8.6.1) — nothing is
    auto-applied here, only exemplars are supplied.
    """
    cfg, conn = open_catalog(config_path)
    try:
        _resolve_drive(conn, slug)  # clean ClickException on an unknown slug
        try:
            provider = llm.get_provider(cfg)
        except llm.LLMConfigError as exc:
            raise click.ClickException(str(exc)) from exc

        exemplars: tuple = ()
        if use_feedback:
            exemplars = miner_mod.mine_corrections(conn).exemplars

        result = tier2_mod.run_tier2(
            conn, provider, cfg, exemplars=exemplars, drive_id=None, limit=limit
        )
        events.emit(
            conn,
            "classify-tier2",
            slug,
            {**result, "exemplars": len(exemplars), "limit": limit},
        )
        conn.commit()
        fb = (
            f" (with {len(exemplars)} mined FR-C7 exemplar(s))" if use_feedback else ""
        )
        bound = f" [placement bounded to {limit} representative object(s)]" if limit else ""
        return [
            f"Tier-2 on '{slug}'{fb}{bound}: {result['trees']} ambiguous tree(s) dispositioned, "
            f"{result['propagated']} member disposition(s) propagated, "
            f"{result['placed']} object(s) placed."
        ]
    finally:
        conn.close()


def _run_vision(config_path: str | None, slug: str) -> list[str]:
    """Run the OPTIONAL, DE-SCOPABLE vision slice (D3-08): FR-S10 + FR-C6.

    Generates thumbnails from CAS bytes for the EXIF-less image candidates, then
    coarsely routes them via the config-selected (local-only) vision provider.
    Inert unless ``[vision].enabled`` is on (the whole slice can be dropped with
    no effect on the rest of Phase 3); a non-vision provider makes the routing a
    clean no-op. The run is catalog-wide per unique object (the slug validates the
    drive and scopes the summary), mirroring ``--tier1``/``--tier2``.
    """
    cfg, conn = open_catalog(config_path)
    try:
        _resolve_drive(conn, slug)  # clean ClickException on an unknown slug
        if not thumbnails.vision_enabled(cfg):
            return [
                f"Vision on '{slug}': disabled ([vision].enabled is off) — the "
                "de-scopable slice is inert (D3-08); nothing done."
            ]
        try:
            provider = llm.get_provider(cfg)
        except llm.LLMConfigError as exc:
            raise click.ClickException(str(exc)) from exc

        # 1. FR-S10: thumbnails from CAS → destination sidecars (never a source).
        thumbed = 0
        writer = CatalogWriter(conn)
        writer.start()
        try:
            for item in vision_mod.select_vision_candidates(conn):
                if thumbnails.make_thumbnail(cfg, conn, writer, item["hash"]):
                    thumbed += 1
        finally:
            writer.close()
        conn.commit()

        # 2. FR-C6: coarse vision routing over the thumbnails (gated by caps.vision).
        result = vision_mod.classify_images(conn, provider, cfg)
        events.emit(conn, "classify-vision", slug, {"thumbnails": thumbed, **result})
        conn.commit()

        if not result["vision"]:
            return [
                f"Vision on '{slug}': {thumbed} thumbnail(s) generated, but the "
                "configured provider is not vision-capable — routing skipped "
                "(clean no-op, D3-08 separability)."
            ]
        return [
            f"Vision on '{slug}': {thumbed} thumbnail(s) generated, "
            f"{result['placed']} EXIF-less image(s) coarsely routed to a top-level "
            "bucket for review (FR-S10/FR-C6)."
        ]
    finally:
        conn.close()


def _render_coverage(cov: dict, fit: dict) -> list[str]:
    lines: list[str] = []
    lines.append(
        f"Tier-1 placement coverage: {cov['coverage_pct']:.1f}% "
        f"({cov['placed']}/{cov['total_keep']} unique keep objects placed, "
        f"{cov['remainder']} Tier-2 remainder) — "
        f"{'MEETS' if cov['meets_target'] else 'BELOW'} the >=80% M2 bar."
    )

    lines.append("")
    lines.append("Per-bucket placement volume:")
    if cov["per_bucket"]:
        lines.extend(
            _table(
                ("BUCKET", "OBJECTS", "BYTES"),
                [(b["bucket"], str(b["objects"]), str(b["bytes"])) for b in cov["per_bucket"]],
            )
        )
    else:
        lines.append("  (no Tier-1 placements yet — run 'classify <slug> --tier1' first)")

    lines.append("")
    lines.append("Taxonomy fit (D3-12; misfits route to review, never an invented folder):")
    lines.extend(
        _table(
            ("BUCKET", "OBJECTS", "BYTES", "NEEDS_REVIEW", "SECOND_LEVEL_FOLDERS"),
            [
                (
                    b["bucket"],
                    str(b["objects"]),
                    str(b["bytes"]),
                    str(b["needs_review"]),
                    ", ".join(b["enumerated_second_level"]) or "(open)",
                )
                for b in fit["buckets"]
            ],
        )
    )

    if fit["needs_review_sample"]:
        lines.append("")
        lines.append(
            f"Needs-review sample ({fit['poorly_fitting']} poorly-fitting placement(s)):"
        )
        for s in fit["needs_review_sample"]:
            lines.append(f"  {str(s['hash'])[:16]}  {s['category']}  — {s['reason']}")
    return lines


def _run_coverage(config_path: str | None, json_output: bool) -> list[str]:
    """Read-only FR-C2 coverage + D3-12 taxonomy-fit report."""
    # Ensure the catalog exists/is migrated (RW), then read through a read-only WAL
    # connection so the report can never mutate the catalog or block the writer.
    cfg, rw = open_catalog(config_path)
    rw.close()
    conn = db.connect_readonly(cfg.catalog_path)
    try:
        cov = coverage_mod.tier1_coverage(conn)
        fit = coverage_mod.taxonomy_fit_report(conn)
    finally:
        conn.close()

    if json_output:
        return [
            json.dumps(
                {
                    "coverage_pct": cov["coverage_pct"],
                    "total_keep": cov["total_keep"],
                    "placed": cov["placed"],
                    "remainder": cov["remainder"],
                    "meets_target": cov["meets_target"],
                    "per_bucket": cov["per_bucket"],
                    "taxonomy_fit": fit,
                }
            )
        ]
    return _render_coverage(cov, fit)


def run(
    config_path: str | None,
    slug: str | None = None,
    *,
    disposition: bool = False,
    tier1: bool = False,
    tier2: bool = False,
    vision: bool = False,
    coverage: bool = False,
    feedback: bool = False,
    limit: int | None = None,
    json_output: bool = False,
) -> list[str]:
    """Dispatch the ``classify`` verb: disposition/Tier-1/Tier-2/vision run or coverage."""
    if disposition:
        if not slug:
            raise click.ClickException(
                "classify --disposition needs a drive slug: 'classify <slug> --disposition'."
            )
        return _run_disposition(config_path, slug)
    if tier1:
        if not slug:
            raise click.ClickException(
                "classify --tier1 needs a drive slug: 'classify <slug> --tier1'."
            )
        return _run_tier1(config_path, slug)
    if tier2:
        if not slug:
            raise click.ClickException(
                "classify --tier2 needs a drive slug: 'classify <slug> --tier2'."
            )
        if limit is not None and limit <= 0:
            raise click.ClickException("classify --tier2 --limit must be a positive integer.")
        return _run_tier2(config_path, slug, use_feedback=feedback, limit=limit)
    if vision:
        if not slug:
            raise click.ClickException(
                "classify --vision needs a drive slug: 'classify <slug> --vision'."
            )
        return _run_vision(config_path, slug)
    if coverage:
        return _run_coverage(config_path, json_output)
    raise click.ClickException(
        "classify needs a mode: '<slug> --disposition' (compose rule keep/skip "
        "verdicts), '<slug> --tier1' (run placement), '<slug> --tier2' (run the "
        "local LLM), '<slug> --vision' (coarse-route EXIF-less images), or "
        "'--coverage' (report)."
    )
