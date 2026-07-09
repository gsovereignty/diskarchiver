"""``pilot`` verb — the label-free M2 gate run + FR-C7 feedback (03-07, quick 260709-n2p).

Runs the live catalog remainder through the real Tier-2 pipeline and reports the
five-component LABEL-FREE M2 gate — NO hand-labelled slice:

  1. NFR-7 full-corpus projection from the MEASURED tokens/s;
  2. FR-C2 Tier-1 coverage (≥80%);
  3. taxonomy-fit — the label-free PLACEMENT-quality signal (top-level-only
     placements route to needs_review, D3-12);
  4. structural zero-unreviewed-skip (the G1 non-negotiable);
  5. selection rule-agreement on the decidable subset (disposition stage only —
     placement has no rule-agreement component, see :mod:`classify.pilot`).

``selection_skip_min_confidence`` is CALIBRATED from the selection rule-agreement
reliability curve; ``placement_min_confidence`` stays at its conservative default.
Terminal-first (plain table / ``--json``), following the M0/M1 ethos — full HTML
review packs are M3 (FR-P2). Presentation only — the scoring/calibration/projection
arithmetic lives in :mod:`diskarchiver.classify.pilot` and
:mod:`diskarchiver.classify.coverage`. With ``--feedback`` it mines manual
corrections into exemplars + candidate rules (FR-C7) instead.
"""

from __future__ import annotations

import json

import click

from .. import llm
from ..catalog import db
from ..classify import coverage as coverage_mod
from ..classify import pilot as pilot_mod
from ..classify import tree_verdict
from ..feedback import miner as miner_mod
from . import open_catalog


def _skip_threshold(cfg) -> float:
    """The strict selection-skip threshold, read exactly as ``tier2.run_tier2`` does."""
    classify_cfg = getattr(cfg, "classify", None) or {}
    return float(
        classify_cfg.get(
            "selection_skip_min_confidence",
            # D-k2o-3 back-compat: honor the pre-rename key if a hand-written live
            # config still uses it (the concept is now "selection").
            classify_cfg.get(
                "disposition_skip_min_confidence",
                tree_verdict.DEFAULT_SELECTION_SKIP_MIN_CONFIDENCE,
            ),
        )
    )


def _payload(conn, run: pilot_mod.PilotRun, cfg, corpus_size: int | None) -> dict:
    """Assemble the five-component label-free gate from the live catalog (read-only)."""
    cov = coverage_mod.tier1_coverage(conn)  # component 2 (FR-C2)
    fit = coverage_mod.taxonomy_fit_report(conn)  # component 3 (taxonomy-fit)
    skip_thr = _skip_threshold(cfg)
    skip_check = pilot_mod.structural_skip_check(conn, skip_thr)  # component 4 (G1)
    agreement = pilot_mod.score_rule_agreement(conn)  # component 5 (selection only)
    thresholds = pilot_mod.calibrate_thresholds(agreement["reliability"])
    corpus = int(corpus_size) if corpus_size else run.object_count
    projection = pilot_mod.project_nfr7(  # component 1 (NFR-7)
        run.tokens_per_sec, corpus, run.tokens_per_object
    )
    return {
        "object_count": run.object_count,
        "tokens_per_sec": run.tokens_per_sec,
        # component 2 — FR-C2 coverage
        "coverage_pct": cov["coverage_pct"],
        "coverage_meets_target": cov["meets_target"],
        # component 3 — taxonomy-fit (the label-free placement-quality signal)
        "poorly_fitting": fit["poorly_fitting"],
        # component 4 — structural zero-unreviewed-skip (G1)
        "unreviewed_low_conf_skips": skip_check["unreviewed_low_conf_skips"],
        "skip_check_pass": skip_check["passes"],
        "skip_threshold": skip_check["skip_threshold"],
        # component 5 — selection rule-agreement on the decidable subset
        "decidable_subset": agreement["total"],
        "agreement": agreement["agree"],
        "agreement_rate": agreement["agreement_rate"],
        # calibrated thresholds (selection from the curve; placement pinned)
        "selection_skip_min_confidence": thresholds["selection_skip_min_confidence"],
        "placement_min_confidence": thresholds["placement_min_confidence"],
        # component 1 — NFR-7 projection
        "projected_wall_clock_hours": projection["projected_wall_clock_hours"],
        "nfr7_ceiling_hours": projection["nfr7_ceiling_hours"],
        "within_nfr7": projection["within_nfr7"],
        "corpus_size": projection["corpus_size"],
        "reliability": agreement["reliability"],
    }


def _render(payload: dict) -> list[str]:
    """Render the label-free gate as a plain block (M0/M1 terminal-first ethos)."""
    lines: list[str] = []
    lines.append(
        f"Label-free M2 gate over the live catalog "
        f"(Tier-2 population: {payload['object_count']} object(s))."
    )
    # component 2
    lines.append(
        f"FR-C2 coverage: {payload['coverage_pct']:.1f}% Tier-1 — "
        f"{'PASS' if payload['coverage_meets_target'] else 'FAIL'} (target ≥80%)."
    )
    # component 3
    lines.append(
        f"Taxonomy-fit (placement quality): {payload['poorly_fitting']} placement(s) "
        "at a top-level bucket only → needs_review (D3-13)."
    )
    # component 4
    lines.append(
        f"G1 zero-unreviewed-skip: {payload['unreviewed_low_conf_skips']} LLM skip(s) "
        f"accepted below confidence {payload['skip_threshold']:.2f} — "
        f"{'PASS' if payload['skip_check_pass'] else 'FAIL'} (must be ZERO)."
    )
    # component 5
    rate = payload["agreement_rate"]
    lines.append(
        f"Selection rule-agreement (decidable subset, {payload['decidable_subset']} "
        f"object(s)): {rate * 100:.1f}% of LLM verdicts agree with the Tier-1 rule."
    )
    lines.append(
        "Calibrated thresholds: "
        f"selection_skip_min_confidence={payload['selection_skip_min_confidence']:.2f} "
        "(from the selection curve), "
        f"placement_min_confidence={payload['placement_min_confidence']:.2f} "
        "(conservative default — placement judged by taxonomy-fit)."
    )
    # component 1
    hours = payload["projected_wall_clock_hours"]
    if hours is None:
        lines.append(
            "NFR-7 projection: UNKNOWN — provider throughput not measured "
            "(tokens_per_sec unavailable); the ceiling cannot be validated."
        )
    else:
        lines.append(
            f"NFR-7 projection: {hours:.2f} h for {payload['corpus_size']} object(s) "
            f"vs the {payload['nfr7_ceiling_hours']:.0f} h ceiling — "
            f"{'WITHIN' if payload['within_nfr7'] else 'OVER'} budget "
            f"(at {payload['tokens_per_sec']} tokens/s)."
        )
    return lines


def _feedback_payload(mined: miner_mod.MinedFeedback) -> dict:
    return {
        "exemplars": list(mined.exemplars),
        "candidate_rules": [
            {"signal": r.signal, "category": r.category, "support": r.support,
             "stage": r.stage}
            for r in mined.candidate_rules
        ],
    }


def _render_feedback(payload: dict) -> list[str]:
    """Render the FR-C7 mined exemplars + candidate rules (M0/M1 terminal ethos)."""
    lines: list[str] = []
    lines.append(f"FR-C7 feedback: {len(payload['exemplars'])} mined exemplar(s) "
                 "(hash into prompt_version when injected).")
    for i, ex in enumerate(payload["exemplars"], 1):
        lines.append(f"  {i}. {ex['category']} <- kind={ex['kind']} dirs={ex['directories']}")
    lines.append("")
    rules = payload["candidate_rules"]
    lines.append(f"Candidate Tier-1 rules ({len(rules)} proposal(s) — human-approved "
                 "into categories.toml, NEVER auto-applied):")
    for r in rules:
        lines.append(f"  {r['signal']} -> {r['category']}  (support={r['support']})")
    if not rules:
        lines.append("  (none — no recurring correction reached the support threshold)")
    return lines


def _run_feedback(config_path: str | None, json_output: bool) -> list[str]:
    """FR-C7 read-only miner surface (``pilot --feedback``) — no new cli verb."""
    cfg, rw = open_catalog(config_path)
    rw.close()
    conn = db.connect_readonly(cfg.catalog_path)
    try:
        mined = miner_mod.mine_corrections(conn)
    finally:
        conn.close()
    payload = _feedback_payload(mined)
    if json_output:
        return [json.dumps(payload)]
    return _render_feedback(payload)


def run(
    config_path: str | None,
    *,
    json_output: bool = False,
    corpus_size: int | None = None,
    feedback: bool = False,
) -> list[str]:
    """Run the label-free M2 gate over the live catalog; report the five components
    (coverage, taxonomy-fit, zero-unreviewed-skip, selection rule-agreement, NFR-7)
    plus the calibrated thresholds (plain table / ``--json``). With ``feedback=True``,
    mine manual corrections into exemplars + candidate rules (FR-C7) instead."""
    if feedback:
        return _run_feedback(config_path, json_output)

    cfg, conn = open_catalog(config_path)
    try:
        try:
            provider = llm.get_provider(cfg)
        except llm.LLMConfigError as exc:
            raise click.ClickException(str(exc)) from exc
        run_result = pilot_mod.run_pilot(conn, provider, cfg)
        payload = _payload(conn, run_result, cfg, corpus_size)
    finally:
        conn.close()

    if json_output:
        return [json.dumps(payload)]
    return _render(payload)
