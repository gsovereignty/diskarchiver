"""FR-C3 Tier-2 orchestration: selection trees + placement remainder (03-05 Task 3).

:func:`run_tier2` runs BOTH Tier-2 stages the LLM owns, in order:

  1. **selection** — ``tree_verdict.classify_ambiguous_trees`` +
     ``tree_verdict.propagate`` (metadata-only, DD-2): the M1-deferred ambiguous
     trees are judged and their verdicts propagate to member objects by
     keep-dominance (FR-C9/Q-20);
  2. **placement** — ``batch.select_remainder`` yields the kept object remainder;
     for each item the FR-C3 CAS excerpt is attached (``excerpt.read_excerpt``)
     BEFORE packing/rendering, so the excerpt is part of the model input AND
     counted by the token estimate; the retry ladder classifies each batch and a
     validated ``stage='placement' tier='llm'`` row is upserted.

Keep-default & review routing: a selection-skip below the strict threshold is
kept + flagged (handled in ``tree_verdict``); a placement below the (looser)
threshold, or with no second-level suggestion, is recorded at the top-level
bucket only — the D3-13 needs-review signal — never a silently-invented folder.
The model's ``dest_path_suggestion`` is recorded as a SUGGESTION STRING only, not
resolved to a filesystem path (sanitization/collision is M3, §12.2).

Audit & idempotency: ``input_digest`` = BLAKE3 of exactly the rendered model
input (which, for placement, includes the excerpt); the ``ON CONFLICT(hash,
stage, tier, source)`` upsert makes a re-run reproduce identical rows; each batch
commits with its ``classify-tier2-batch`` event, and a re-run skips items already
carrying a current-``source`` row, so it resumes from the first incomplete batch
without rewriting committed rows (NFR-2). Single-threaded: exactly one writer on
the one connection (the ``approve.py`` atomic-per-unit pattern).
"""

from __future__ import annotations

import sqlite3

import blake3

from diskarchiver import events
from diskarchiver.classify import excerpt as excerpt_mod
from diskarchiver.classify import placement_rules, tree_verdict
from diskarchiver.llm import batch
from diskarchiver.llm import prompt as prompt_mod
from diskarchiver.llm.retry import SUPERSEDE_ON_PROMPT_CHANGE_SQL, run_batch, tier2_source

#: Looser default placement confidence floor (pilot-tunable, D3-11): below this a
#: placement is recorded at the top-level bucket only (needs_review, D3-13).
DEFAULT_PLACEMENT_MIN_CONFIDENCE = 0.70

_PLACEMENT_LLM_UPSERT_SQL = (
    "INSERT INTO classifications "
    "(hash, stage, tier, source, category, dest_suggestion, confidence, rationale, "
    "input_digest, status, created_at) "
    "VALUES (?, 'placement', 'llm', ?, ?, ?, ?, ?, ?, 'proposed', ?) "
    "ON CONFLICT(hash, stage, tier, source) DO UPDATE SET "
    "category=excluded.category, dest_suggestion=excluded.dest_suggestion, "
    "confidence=excluded.confidence, rationale=excluded.rationale, "
    "input_digest=excluded.input_digest, status='proposed', created_at=excluded.created_at"
)


def _input_digest(stage: str, item: dict, exemplars) -> str:
    """BLAKE3 of exactly the rendered model input (FR-C5); includes the excerpt."""
    rendered = prompt_mod.render_prompt(stage, item, list(exemplars))
    return blake3.blake3(rendered.full.encode("utf-8")).hexdigest()


def _model_name(cfg) -> str:
    return (getattr(cfg, "llm", None) or {}).get("model") or "mock"


def _classify_cfg(cfg) -> dict:
    return getattr(cfg, "classify", None) or {}


def _placement_row(
    result: dict, threshold: float
) -> tuple[str, str, float | None, str | None] | None:
    """Map a placement ladder result to ``(category, dest_suggestion, confidence, rationale)``.

    Returns ``None`` for a malformed (never-validated) result — the object is left
    unplaced (it stays in the reviewable remainder), never dropped or mis-placed.
    A confident, second-level-bearing suggestion is recorded verbatim; anything
    below threshold, model-flagged, or lacking a second level is recorded at the
    top-level bucket only (D3-13 needs_review).
    """
    if result.get("status") == "needs_review" or result.get("verdict") is None:
        return None
    verdict = result["verdict"]
    bucket = placement_rules.place(verdict["category"])  # closed nine-bucket guard
    confidence = verdict["confidence"]
    suggestion = verdict.get("dest_path_suggestion") or ""
    fits = (
        confidence >= threshold
        and not bool(verdict["needs_review"])
        and "/" in suggestion
    )
    dest_suggestion = suggestion if fits else bucket
    return bucket, dest_suggestion, confidence, verdict.get("rationale")


def _completed_hashes(conn: sqlite3.Connection, source: str) -> set[bytes]:
    """Hashes already carrying a current-``source`` placement row (resume skip set)."""
    return {
        row[0]
        for row in conn.execute(
            "SELECT hash FROM classifications "
            "WHERE stage='placement' AND tier='llm' AND source=?",
            (source,),
        ).fetchall()
    }


def _run_placement(
    conn: sqlite3.Connection,
    provider,
    cfg,
    *,
    prompt_version: str,
    source: str,
    threshold: float,
    capabilities,
    exemplars,
    limit: int | None = None,
) -> int:
    """Run the FR-C3 placement stage over the kept remainder; return rows written.

    ``limit`` bounds the remainder to a representative kind-stratified sample
    (:func:`batch.select_remainder`) for bounded dry-runs; ``None`` = the full
    remainder.
    """
    items = batch.select_remainder(conn, limit=limit)
    done = _completed_hashes(conn, source)
    items = [i for i in items if i["hash"] not in done]  # resume: skip completed
    if not items:
        return 0

    for item in items:
        # Thread the mined FR-C7 exemplars onto the item the adapter reads
        # (WR-03): the adapters render from ``item.get("exemplars", [])``, so the
        # rendered prompt now matches EXACTLY the exemplar list folded into
        # ``input_digest`` below — no digest/render divergence when exemplars are
        # non-empty (FR-C5), and the feedback loop actually reaches the model.
        item["exemplars"] = list(exemplars)
        item["excerpt"] = excerpt_mod.read_excerpt(cfg, item["hash"])  # FR-C3 CAS read
        item["input_digest"] = _input_digest("placement", item, exemplars)

    written = 0
    for group in batch.pack_batches(items, capabilities, "placement"):
        members = group["items"]
        ladder = run_batch(members, provider, prompt_version)
        created_at = events.utc_now()
        rows: list[tuple] = []
        for item, result in zip(members, ladder, strict=True):
            mapped = _placement_row(result, threshold)
            if mapped is None:
                continue  # unplaced → stays in the reviewable remainder (never dropped)
            category, dest_suggestion, confidence, rationale = mapped
            rows.append(
                (item["hash"], source, category, dest_suggestion, confidence,
                 rationale, item["input_digest"], created_at)
            )
        for row in rows:
            conn.execute(SUPERSEDE_ON_PROMPT_CHANGE_SQL, (row[0], "placement", source))
        if rows:
            conn.executemany(_PLACEMENT_LLM_UPSERT_SQL, rows)
        events.emit(
            conn,
            "classify-tier2-batch",
            "placement",
            {"batch": group["resume_key"], "rows": len(rows)},
        )
        conn.commit()
        written += len(rows)
    return written


def run_tier2(
    conn: sqlite3.Connection, provider, cfg, *, exemplars=(), drive_id=None, limit=None
) -> dict:
    """Run the full Tier-2 pass (selection trees + placement remainder).

    Returns ``{"trees", "propagated", "placed"}`` counts. Thresholds and the
    excerpt size come from ``cfg.classify`` (pilot-tunable, D3-11/Q-8). Idempotent
    and resumable: committed batches survive interruption and are skipped on
    re-run; unchanged inputs reproduce identical rows.

    ``limit`` (when set) bounds the PLACEMENT stage to a representative
    kind-stratified sample of that many objects — for bounded dry-runs against a
    live endpoint; the selection-tree stage is unaffected. ``None`` runs the full
    remainder.
    """
    model = _model_name(cfg)
    classify_cfg = _classify_cfg(cfg)
    caps = provider.probe()

    disp_pv = prompt_mod.prompt_version(
        "disposition", prompt_mod.render_prompt("disposition", {}, list(exemplars)).system
    )
    place_pv = prompt_mod.prompt_version(
        "placement", prompt_mod.render_prompt("placement", {}, list(exemplars)).system
    )
    place_source = tier2_source(model, place_pv)

    skip_threshold = float(classify_cfg.get(
        "selection_skip_min_confidence",
        # D-k2o-3 back-compat: read the pre-rename key if a hand-written live
        # config still uses the pre-rename key (the concept is now "selection").
        classify_cfg.get(
            "disposition_skip_min_confidence",
            tree_verdict.DEFAULT_SELECTION_SKIP_MIN_CONFIDENCE,
        ),
    ))
    place_threshold = float(classify_cfg.get(
        "placement_min_confidence", DEFAULT_PLACEMENT_MIN_CONFIDENCE
    ))

    # ── stage 1: selection (metadata-only) ──
    tree_results = tree_verdict.classify_ambiguous_trees(
        conn, provider, model, disp_pv,
        exemplars=exemplars, skip_threshold=skip_threshold, capabilities=caps,
    )
    disp_source = tier2_source(model, disp_pv)
    propagated = tree_verdict.propagate(conn, disp_source)

    # ── stage 2: placement (+ FR-C3 CAS excerpt) ──
    placed = _run_placement(
        conn, provider, cfg,
        prompt_version=place_pv, source=place_source, threshold=place_threshold,
        capabilities=caps, exemplars=exemplars, limit=limit,
    )

    return {"trees": len(tree_results), "propagated": propagated, "placed": placed}
