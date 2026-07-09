"""The label-free M2 gate scorer (03-07 Task 1, quick 260709-n2p).

The M2 gate is judged on a REAL localhost run over the live catalog — there is NO
hand-labelled gold set (the product requires no human labelling; the only human
step is reviewing the flagged ``needs_review`` queue, G5). The gate is five
components:

  1. **NFR-7 projection** — full-corpus wall-clock from the pilot's MEASURED
     tokens/s vs the ~2-week ceiling (:func:`project_nfr7`, reusing
     :mod:`diskarchiver.llm.estimate`).
  2. **FR-C2 coverage** — Tier-1 rules cover ≥80% of unique keep objects
     (``coverage.tier1_coverage``; command layer).
  3. **Taxonomy-fit** — placements land in real taxonomy folders; top-level-only →
     ``needs_review`` (``coverage.taxonomy_fit_report``; command layer). THIS is the
     label-free PLACEMENT-quality signal — placement has NO rule-agreement
     component (see 5).
  4. **Structural zero-unreviewed-skip** (:func:`structural_skip_check`) — the G1
     non-negotiable, proven WITHOUT knowing the "right" answer: no LLM ``skip:*``
     selection verdict may be accepted below ``selection_skip_min_confidence``.
  5. **Rule-agreement on the decidable SELECTION subset** (:func:`score_rule_agreement`)
     — the label-free accuracy proxy, DISPOSITION STAGE ONLY. On hashes carrying
     BOTH a deterministic ``tier='rule'`` and an ``tier='llm'`` disposition verdict,
     measure the fraction where the LLM AGREES with the rule (the rule =
     pseudo-ground-truth). Placement CANNOT have a rule-agreement component:
     ``llm/batch.py::_REMAINDER_SQL`` only routes objects with NO ``tier='rule'``
     placement row to Tier-2, so a hash never carries both a rule and an LLM
     placement row — placement quality is judged by taxonomy-fit (3) instead.

:func:`calibrate_thresholds` derives ONLY the G1-critical
``selection_skip_min_confidence`` from the selection rule-agreement reliability
curve; ``placement_min_confidence`` is NOT derived from any curve — it stays at the
conservative ``tier2.DEFAULT_PLACEMENT_MIN_CONFIDENCE`` (misplacements are cheap and
recoverable, FR-P6).

Everything here is read-only over an already-open ``sqlite3.Connection``
(``coverage.py``/``reports.py`` convention — SELECT only, no writes, no OS calls),
deterministic against the MOCK provider so the machinery is fully exercised without
a live model; the real run on a local runtime is the end-of-phase human-check.
"""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass, field

from diskarchiver.classify import tier2
from diskarchiver.llm import estimate as estimate_mod

#: Reliability-curve resolution: ten 0.1-wide confidence bins over [0, 1].
_N_BINS = 10


@dataclass(frozen=True)
class PilotRun:
    """The throughput outcome of running the live remainder through the pipeline."""

    tokens_per_sec: float | None
    elapsed_s: float
    object_count: int
    tokens_per_object: float
    counts: dict = field(default_factory=dict)


# ── running the live remainder through the real Tier-2 pipeline ───────────────


def run_pilot(conn, provider, cfg) -> PilotRun:
    """Run the live catalog remainder through the real Tier-2 pipeline; capture the
    measured throughput (the NFR-7 half of the label-free gate).

    The pipeline (:func:`tier2.run_tier2`) is itself resumable per batch (NFR-2) and
    idempotent, so an interrupted pilot resumes from the last committed batch on
    re-run. ``tokens_per_sec`` is the provider's MEASURED throughput (from
    :meth:`Provider.probe` — a timed request on a real adapter, 03-06), falling
    back to the empirical ``est_tokens / elapsed`` when the probe is silent. There
    is NO labelled input: the accuracy signals come from the catalog's own
    rule/LLM rows (:func:`score_rule_agreement`) and the taxonomy-fit report.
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

    return PilotRun(
        tokens_per_sec=tokens_per_sec,
        elapsed_s=elapsed,
        object_count=object_count,
        tokens_per_object=tokens_per_object,
        counts=counts,
    )


# ── component 4: structural zero-unreviewed-skip (the G1 non-negotiable) ──────

# Count LLM selection skips accepted below the strict threshold (the literal
# on-disk stage token 'disposition' is the sanctioned FR-C5 idempotency string).
_LOW_CONF_SKIP_SQL = (
    "SELECT COUNT(*) FROM classifications "
    "WHERE stage='disposition' AND tier='llm' AND category LIKE 'skip:%' "
    "AND (confidence IS NULL OR confidence < ?)"
)


def structural_skip_check(conn, skip_threshold: float) -> dict:
    """Component 4: prove NO LLM selection skip was accepted below the threshold.

    Per :func:`tree_verdict._tree_verdict_row`, an LLM skip row is only written when
    ``confident_skip`` (confidence ≥ threshold); any below-threshold or
    NULL-confidence LLM ``skip:*`` disposition row is a silent low-confidence
    discard — the G1 failure — detectable WITHOUT knowing the "right" answer.
    Returns ``passes=True`` iff the count is zero. Read-only.
    """
    (n,) = conn.execute(_LOW_CONF_SKIP_SQL, (skip_threshold,)).fetchone()
    n = int(n)
    return {
        "unreviewed_low_conf_skips": n,
        "skip_threshold": float(skip_threshold),
        "passes": n == 0,
    }


# ── component 5: rule-agreement on the decidable SELECTION subset ─────────────

# Every disposition verdict per tier; ORDER BY created_at so the LAST row read per
# hash is the latest (mirrors pilot's ORDER BY created_at DESC LIMIT 1 idiom).
_DISPOSITION_RULE_SQL = (
    "SELECT hash, category, created_at FROM classifications "
    "WHERE stage='disposition' AND tier='rule' ORDER BY hash, created_at"
)
_DISPOSITION_LLM_SQL = (
    "SELECT hash, category, confidence, created_at FROM classifications "
    "WHERE stage='disposition' AND tier='llm' ORDER BY hash, created_at"
)


def _bin_index(confidence: float) -> int:
    return min(_N_BINS - 1, max(0, int(confidence * _N_BINS)))


def _norm(category: str | None) -> str:
    """Normalize a disposition category to ``'skip'`` or ``'keep'``."""
    return "skip" if (category or "").startswith("skip") else "keep"


def score_rule_agreement(conn) -> dict:
    """Component 5: LLM/rule agreement on the decidable SELECTION subset (label-free).

    DISPOSITION STAGE ONLY (takes NO ``stage`` parameter). At disposition, the
    Tier-1 rule and Tier-2 LLM verdicts genuinely coexist (e.g. tree members), so
    the deterministic rule serves as pseudo-ground-truth. The decidable subset =
    hashes carrying BOTH a ``stage='disposition' tier='rule'`` verdict AND a
    ``stage='disposition' tier='llm'`` verdict (latest row each). Agreement:
    normalize each category to ``skip``/``keep``; agree = equal.

    There is deliberately NO placement branch: ``llm/batch.py::_REMAINDER_SQL`` only
    routes objects lacking a ``tier='rule'`` placement row to Tier-2 placement, so
    no hash ever carries BOTH a rule and an LLM placement row — a placement
    rule-agreement scorer would always measure the empty set. Placement quality is
    judged by :func:`coverage.taxonomy_fit_report` instead.

    Returns ``{"stage": "disposition", "total", "agree", "agreement_rate",
    "reliability": bins}``; each bin carries ``count``/``agree``/``agreement_rate``
    plus ``disagree_false_skips`` (LLM skipped but the rule kept — the
    pseudo-false-skip that feeds :func:`calibrate_thresholds`). Read-only.
    """
    rule_cat: dict[bytes, str] = {}
    for h, category, _created in conn.execute(_DISPOSITION_RULE_SQL):
        rule_cat[h] = category  # ordered ascending → last write is the latest
    llm_row: dict[bytes, tuple[str | None, float | None]] = {}
    for h, category, confidence, _created in conn.execute(_DISPOSITION_LLM_SQL):
        llm_row[h] = (category, confidence)

    bins = [
        {
            "lo": i / _N_BINS,
            "hi": (i + 1) / _N_BINS,
            "count": 0,
            "agree": 0,
            "disagree_false_skips": 0,
        }
        for i in range(_N_BINS)
    ]

    total = 0
    agree_total = 0
    for h, rule_category in rule_cat.items():
        if h not in llm_row:
            continue  # not in the decidable subset (no coexisting LLM verdict)
        llm_category, confidence = llm_row[h]
        rule_norm = _norm(rule_category)
        llm_norm = _norm(llm_category)
        agrees = rule_norm == llm_norm
        false_skip = llm_norm == "skip" and rule_norm == "keep"
        total += 1
        if agrees:
            agree_total += 1
        if confidence is not None:
            b = bins[_bin_index(confidence)]
            b["count"] += 1
            if agrees:
                b["agree"] += 1
            if false_skip:
                b["disagree_false_skips"] += 1

    for b in bins:
        b["agreement_rate"] = (b["agree"] / b["count"]) if b["count"] else None

    return {
        "stage": "disposition",
        "total": total,
        "agree": agree_total,
        "agreement_rate": (agree_total / total) if total else 0.0,
        "reliability": bins,
    }


def calibrate_thresholds(selection_reliability: Sequence[dict]) -> dict:
    """Derive the M2-gate thresholds — EXPLICIT about which curve feeds which knob.

    The single argument is the DISPOSITION (selection) rule-agreement reliability
    curve from :func:`score_rule_agreement` ("correct" = "agrees with the rule").

    * ``selection_skip_min_confidence`` (the G1-critical threshold) is CALIBRATED
      from that curve: the ``hi`` of the highest bin still holding a
      ``disagree_false_skips`` (the LLM skipped where the rule kept), or ``0.0`` when
      none — a skip is only accepted at/above this confidence, guaranteeing the
      structural zero-unreviewed-skip bar.
    * ``placement_min_confidence`` is NOT calibrated from any rule-agreement curve.
      It is pinned to the conservative code default
      :data:`tier2.DEFAULT_PLACEMENT_MIN_CONFIDENCE`: misplacements are cheap and
      recoverable (FR-P6) and placement quality is gated by taxonomy-fit, so
      placement confidence stays at its conservative default under the label-free
      gate. (This wiring is deliberately explicit so the two curves cannot be
      crossed — placement has no rule-agreement curve to derive from.)
    """
    false_skip_bins = [
        b for b in selection_reliability if b.get("disagree_false_skips", 0) > 0
    ]
    selection_skip_min_confidence = (
        max(b["hi"] for b in false_skip_bins) if false_skip_bins else 0.0
    )
    return {
        "selection_skip_min_confidence": selection_skip_min_confidence,
        "placement_min_confidence": tier2.DEFAULT_PLACEMENT_MIN_CONFIDENCE,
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
