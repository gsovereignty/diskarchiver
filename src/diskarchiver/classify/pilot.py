"""The 1k-object pilot harness — the M2 gate artifact (03-07 Task 1).

The pilot is the concrete evidence the M2 gate is judged on. It runs a labelled
slice through the REAL Tier-2 pipeline (:func:`classify.tier2.run_tier2` — same
provider, same retry ladder, same keep-default/review routing), then:

  * scores it against the **D3-10 asymmetric bar** — ZERO *unreviewed* disposition
    false-skips (the G1 non-negotiable; a skip routed to review is SAFE, only an
    accepted wrong skip counts) and ≈90% correct placement bucket (misplacements
    are cheap, recoverable by an FR-P6 migration);
  * builds a confidence **reliability curve** (confidence bin → observed accuracy)
    used to **CALIBRATE** the two D3-11 thresholds — the strict
    ``disposition_skip_min_confidence`` set to the level where unreviewed
    false-skips reach zero, and the looser ``placement_min_confidence`` set to the
    knee meeting ≈90% — rather than pinning them up front;
  * projects the full-corpus wall-clock from the pilot's MEASURED tokens/s against
    the NFR-7 ~2-week ceiling (reusing :mod:`diskarchiver.llm.estimate`).

Everything here is deterministic against the MOCK provider so the machinery is
fully exercised without a live model; the real 1k-object run on a local runtime is
the end-of-phase human-check (the actual gate artifact).

Scoring operates on :class:`PilotResult` records (what the pipeline DID) joined to
:class:`Labelled` gold answers, so the pass/fail bars cannot be gamed: a
review-routed disposition miss is structurally excluded from the false-skip count
(T-3-04), and placement accuracy is the correct-top-level-bucket fraction.
"""

from __future__ import annotations

import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from diskarchiver.classify import tier2, tree_verdict
from diskarchiver.llm import estimate as estimate_mod

#: D3-10 placement bar: the target correct-bucket fraction (≈90%). Misplacements
#: are cheap (FR-P6 migration), so placement is judged looser than disposition.
PLACEMENT_TARGET_ACCURACY = 0.90

#: Reliability-curve resolution: ten 0.1-wide confidence bins over [0, 1].
_N_BINS = 10


@dataclass(frozen=True)
class Labelled:
    """One gold-labelled pilot item.

    ``id`` is the hex object hash (placement) or the hex tree_hash / ``tree:<hex>``
    (disposition). Exactly one of ``gold_disposition`` (``keep``/``skip``) or
    ``gold_category`` (a top-level bucket) is set, matching ``stage``.
    """

    id: str
    stage: str
    gold_disposition: str | None = None
    gold_category: str | None = None


@dataclass(frozen=True)
class PilotResult:
    """What the pipeline recorded for one object: the verdict + its review routing.

    ``category`` is the recorded ``classifications.category`` (``keep`` / ``skip:*``
    for disposition, a top-level bucket for placement). ``needs_review`` is the
    pipeline's routing decision — a below-threshold / top-level-only / model-flagged
    verdict — which is what makes a wrong skip SAFE (D3-10).
    """

    id: str
    stage: str
    category: str | None
    confidence: float | None
    needs_review: bool


@dataclass(frozen=True)
class PilotRun:
    """The outcome of running the labelled slice through the real pipeline."""

    results: list[PilotResult]
    tokens_per_sec: float | None
    elapsed_s: float
    object_count: int
    tokens_per_object: float
    counts: dict = field(default_factory=dict)


# ── running the labelled slice through the real Tier-2 pipeline ───────────────


def _decode_id(item_id: str) -> bytes:
    """Decode a pilot id to its ``classifications.hash`` bytes (``tree:`` stripped)."""
    hex_part = item_id.split(":", 1)[1] if item_id.startswith("tree:") else item_id
    return bytes.fromhex(hex_part)


def _thresholds(cfg) -> tuple[float, float]:
    classify_cfg = getattr(cfg, "classify", None) or {}
    skip_thr = float(classify_cfg.get(
        "disposition_skip_min_confidence",
        tree_verdict.DEFAULT_DISPOSITION_SKIP_MIN_CONFIDENCE,
    ))
    place_thr = float(classify_cfg.get(
        "placement_min_confidence", tier2.DEFAULT_PLACEMENT_MIN_CONFIDENCE
    ))
    return skip_thr, place_thr


_ROW_SQL = (
    "SELECT category, dest_suggestion, confidence FROM classifications "
    "WHERE hash=? AND stage=? AND tier='llm' AND status='proposed' "
    "ORDER BY created_at DESC LIMIT 1"
)


def _collect_results(conn, labelled: Sequence[Labelled], cfg) -> list[PilotResult]:
    """Read back the pipeline's per-object verdicts + derive their review routing.

    ``needs_review`` is derived exactly as the Tier-2 writer encodes it (03-05):
    a placement at the top-level bucket only (no ``/`` in ``dest_suggestion``) or
    below the placement threshold; a disposition kept below the strict skip
    threshold. Recorded ``skip:*`` rows are accepted (never needs_review).
    """
    skip_thr, place_thr = _thresholds(cfg)
    results: list[PilotResult] = []
    for label in labelled:
        row = conn.execute(_ROW_SQL, (_decode_id(label.id), label.stage)).fetchone()
        if row is None:
            continue  # never classified (e.g. no CAS/excerpt yet) — omit, never guess
        category, dest, confidence = row
        if label.stage == "placement":
            top_level_only = not (dest and "/" in dest)
            below = confidence is not None and confidence < place_thr
            needs_review = top_level_only or below
        else:
            recorded_skip = bool(category) and category.startswith("skip")
            needs_review = (not recorded_skip) and (
                confidence is not None and confidence < skip_thr
            )
        results.append(
            PilotResult(
                id=label.id,
                stage=label.stage,
                category=category,
                confidence=confidence,
                needs_review=needs_review,
            )
        )
    return results


def run_pilot(conn, provider, labelled: Sequence[Labelled], cfg) -> PilotRun:
    """Run the labelled slice through the real Tier-2 pipeline; capture per-object
    verdicts + the measured throughput.

    The pipeline (:func:`tier2.run_tier2`) is itself resumable per batch (NFR-2) and
    idempotent, so an interrupted pilot resumes from the last committed batch on
    re-run. ``tokens_per_sec`` is the provider's MEASURED throughput (from
    :meth:`Provider.probe` — a timed request on a real adapter, 03-06), falling
    back to the empirical ``est_tokens / elapsed`` when the probe is silent.
    """
    caps = provider.probe()
    caps_cfg = estimate_mod.run_caps_from_config(cfg)
    classify_cfg = getattr(cfg, "classify", None) or {}
    # Measure the object count + per-object token cost BEFORE the run (the
    # remainder empties as rows are written), reusing the FR-C8 estimator math.
    pre = estimate_mod.estimate_run(conn, caps, caps_cfg, classify_cfg=classify_cfg)
    object_count = int(pre["object_count"])
    est_tokens = int(pre["est_tokens"])
    tokens_per_object = (est_tokens / object_count) if object_count else 0.0

    t0 = time.monotonic()
    counts = tier2.run_tier2(conn, provider, cfg)
    elapsed = time.monotonic() - t0

    tokens_per_sec = caps.tokens_per_sec
    if not tokens_per_sec and elapsed > 0 and est_tokens:
        tokens_per_sec = est_tokens / elapsed  # empirical fallback

    results = _collect_results(conn, labelled, cfg)
    return PilotRun(
        results=results,
        tokens_per_sec=tokens_per_sec,
        elapsed_s=elapsed,
        object_count=object_count,
        tokens_per_object=tokens_per_object,
        counts=counts,
    )


# ── scoring against the D3-10 bars + the reliability curve ────────────────────


def _bin_index(confidence: float) -> int:
    return min(_N_BINS - 1, max(0, int(confidence * _N_BINS)))


def _is_correct(result: PilotResult, gold: Labelled) -> bool:
    if result.stage == "placement":
        return result.category == gold.gold_category
    recorded = "skip" if (result.category or "").startswith("skip") else "keep"
    return recorded == gold.gold_disposition


def _is_false_skip(result: PilotResult, gold: Labelled) -> bool:
    """An UNREVIEWED wrong skip — the D3-10/T-3-04 failure (never a review-routed miss)."""
    if result.stage != "disposition":
        return False
    recorded_skip = bool(result.category) and result.category.startswith("skip")
    return recorded_skip and gold.gold_disposition == "keep" and not result.needs_review


def score_pilot(
    results: Sequence[PilotResult], labels: Mapping[str, Labelled]
) -> dict:
    """Score ``results`` against their gold ``labels`` (D3-10 bars + reliability curve).

    Returns ``disposition_false_skips`` (unreviewed wrong skips — the count that
    MUST be zero to pass), ``placement_total`` / ``placement_correct`` /
    ``placement_accuracy`` (the ≈90% bar), and ``reliability`` — a list of
    confidence bins each carrying ``count``/``correct``/``accuracy`` plus the
    per-bin ``false_skips`` and placement tallies :func:`calibrate_thresholds` needs.
    """
    bins = [
        {
            "lo": i / _N_BINS,
            "hi": (i + 1) / _N_BINS,
            "count": 0,
            "correct": 0,
            "false_skips": 0,
            "placement_count": 0,
            "placement_correct": 0,
        }
        for i in range(_N_BINS)
    ]

    disposition_false_skips = 0
    placement_total = 0
    placement_correct = 0

    for result in results:
        gold = labels.get(result.id)
        if gold is None:
            continue
        correct = _is_correct(result, gold)
        false_skip = _is_false_skip(result, gold)
        if false_skip:
            disposition_false_skips += 1
        if result.stage == "placement":
            placement_total += 1
            if correct:
                placement_correct += 1
        if result.confidence is not None:
            b = bins[_bin_index(result.confidence)]
            b["count"] += 1
            if correct:
                b["correct"] += 1
            if false_skip:
                b["false_skips"] += 1
            if result.stage == "placement":
                b["placement_count"] += 1
                if correct:
                    b["placement_correct"] += 1

    for b in bins:
        b["accuracy"] = (b["correct"] / b["count"]) if b["count"] else None

    return {
        "disposition_false_skips": disposition_false_skips,
        "placement_total": placement_total,
        "placement_correct": placement_correct,
        "placement_accuracy": (placement_correct / placement_total)
        if placement_total
        else 0.0,
        "reliability": bins,
    }


def calibrate_thresholds(reliability: Sequence[dict]) -> dict:
    """Derive the two D3-11 thresholds from the reliability curve (never pinned).

    * ``disposition_skip_min_confidence`` = the level at/above which NO unreviewed
      false-skip is accepted — the ``hi`` of the highest bin still holding a
      false-skip (``0.0`` when the pilot produced none). A skip is only accepted at
      or above this confidence, guaranteeing the D3-10 zero-false-skip bar.
    * ``placement_min_confidence`` = the knee: the lowest bin ``lo`` at/above which
      the cumulative placement accuracy meets :data:`PLACEMENT_TARGET_ACCURACY`
      (``1.0`` when no operating point reaches it).
    """
    false_skip_bins = [b for b in reliability if b.get("false_skips", 0) > 0]
    disposition_skip_min_confidence = (
        max(b["hi"] for b in false_skip_bins) if false_skip_bins else 0.0
    )

    placement_min_confidence = 1.0
    for cut in sorted({b["lo"] for b in reliability}):
        total = sum(
            b["placement_count"] for b in reliability if b["lo"] >= cut
        )
        correct = sum(
            b["placement_correct"] for b in reliability if b["lo"] >= cut
        )
        if total and (correct / total) >= PLACEMENT_TARGET_ACCURACY:
            placement_min_confidence = cut
            break

    return {
        "disposition_skip_min_confidence": disposition_skip_min_confidence,
        "placement_min_confidence": placement_min_confidence,
    }


# ── NFR-7 full-corpus projection from the pilot's measured throughput ─────────


def project_nfr7(
    measured_tokens_per_sec: float | None,
    corpus_size: int,
    tokens_per_object: float,
    *,
    retry_overhead_factor: float = estimate_mod.DEFAULT_RETRY_OVERHEAD_FACTOR,
) -> dict:
    """Project the full-corpus wall-clock vs the NFR-7 ceiling from measured tokens/s.

    Reuses :func:`estimate.project_wall_clock_hours` (the FR-C8 math): ``est_tokens
    = tokens_per_object × corpus_size`` charged at ``measured_tokens_per_sec`` with
    the retry-overhead factor. Returns ``projected_wall_clock_hours=None`` and
    ``within_nfr7=False`` when throughput is unknown (an un-probed provider can
    never validate NFR-7 — it is refused, never assumed to pass).
    """
    est_tokens = int(round(tokens_per_object * corpus_size))
    hours = estimate_mod.project_wall_clock_hours(
        est_tokens, measured_tokens_per_sec, retry_overhead_factor
    )
    within = hours is not None and hours <= estimate_mod.NFR7_CEILING_HOURS
    return {
        "corpus_size": int(corpus_size),
        "tokens_per_object": tokens_per_object,
        "measured_tokens_per_sec": measured_tokens_per_sec,
        "est_tokens": est_tokens,
        "retry_overhead_factor": retry_overhead_factor,
        "projected_wall_clock_hours": hours,
        "nfr7_ceiling_hours": estimate_mod.NFR7_CEILING_HOURS,
        "within_nfr7": within,
    }
