"""``pilot`` verb — the 1k-object M2 gate run + FR-C7 feedback (03-07).

Runs a labelled slice through the real Tier-2 pipeline and reports the M2 gate
evidence: the D3-10 asymmetric bars (ZERO unreviewed disposition false-skips,
≈90% placement), the two D3-11 confidence thresholds CALIBRATED from the pilot's
reliability curve, and the NFR-7 full-corpus projection from the measured
tokens/s. Terminal-first (plain table / ``--json``), following the M0/M1 ethos —
full HTML review packs are M3 (FR-P2).

The labelled slice is a JSON file of ``{"id", "stage", "gold_disposition" |
"gold_category"}`` records; its ids match the catalog objects/trees a real run
classifies. Presentation only — the scoring/calibration/projection arithmetic
lives in :mod:`diskarchiver.classify.pilot`.
"""

from __future__ import annotations

import json

import click

from .. import llm
from ..catalog import db
from ..classify import pilot as pilot_mod
from ..feedback import miner as miner_mod
from . import open_catalog


def _load_labelled(labelled_path: str) -> list[pilot_mod.Labelled]:
    """Parse the labelled-slice JSON into :class:`~diskarchiver.classify.pilot.Labelled`."""
    try:
        with open(labelled_path, encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        raise click.ClickException(f"could not read labelled set {labelled_path!r}: {exc}") from exc
    if not isinstance(raw, list):
        raise click.ClickException("labelled set must be a JSON list of label records.")
    labelled: list[pilot_mod.Labelled] = []
    for rec in raw:
        if not isinstance(rec, dict) or "id" not in rec or "stage" not in rec:
            raise click.ClickException(
                "each labelled record needs at least 'id' and 'stage'."
            )
        labelled.append(
            pilot_mod.Labelled(
                id=str(rec["id"]),
                stage=str(rec["stage"]),
                gold_disposition=rec.get("gold_disposition"),
                gold_category=rec.get("gold_category"),
            )
        )
    return labelled


def _payload(run: pilot_mod.PilotRun, labelled, corpus_size: int | None) -> dict:
    score = pilot_mod.score_pilot(run.results, {label.id: label for label in labelled})
    thresholds = pilot_mod.calibrate_thresholds(score["reliability"])
    corpus = int(corpus_size) if corpus_size else run.object_count
    projection = pilot_mod.project_nfr7(
        run.tokens_per_sec, corpus, run.tokens_per_object
    )
    return {
        "object_count": run.object_count,
        "scored": len(run.results),
        "tokens_per_sec": run.tokens_per_sec,
        "disposition_false_skips": score["disposition_false_skips"],
        "disposition_bar_pass": score["disposition_false_skips"] == 0,
        "placement_total": score["placement_total"],
        "placement_correct": score["placement_correct"],
        "placement_accuracy": score["placement_accuracy"],
        "placement_bar_pass": score["placement_accuracy"]
        >= pilot_mod.PLACEMENT_TARGET_ACCURACY,
        "disposition_skip_min_confidence": thresholds["disposition_skip_min_confidence"],
        "placement_min_confidence": thresholds["placement_min_confidence"],
        "projected_wall_clock_hours": projection["projected_wall_clock_hours"],
        "nfr7_ceiling_hours": projection["nfr7_ceiling_hours"],
        "within_nfr7": projection["within_nfr7"],
        "corpus_size": projection["corpus_size"],
        "reliability": score["reliability"],
    }


def _render(payload: dict) -> list[str]:
    """Render the pilot report as a plain block (M0/M1 terminal-first ethos)."""
    lines: list[str] = []
    lines.append(
        f"Pilot: {payload['scored']} labelled object(s) scored "
        f"(catalog Tier-2 population: {payload['object_count']})."
    )
    lines.append(
        f"D3-10 disposition bar: {payload['disposition_false_skips']} unreviewed "
        f"false-skip(s) — {'PASS' if payload['disposition_bar_pass'] else 'FAIL'} "
        "(must be ZERO)."
    )
    lines.append(
        f"D3-10 placement bar: {payload['placement_accuracy'] * 100:.1f}% correct "
        f"bucket ({payload['placement_correct']}/{payload['placement_total']}) — "
        f"{'PASS' if payload['placement_bar_pass'] else 'FAIL'} (target "
        f"{pilot_mod.PLACEMENT_TARGET_ACCURACY * 100:.0f}%)."
    )
    lines.append(
        "D3-11 calibrated thresholds: "
        f"disposition_skip_min_confidence={payload['disposition_skip_min_confidence']:.2f}, "
        f"placement_min_confidence={payload['placement_min_confidence']:.2f}."
    )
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
    labelled_path: str | None = None,
    *,
    json_output: bool = False,
    corpus_size: int | None = None,
    feedback: bool = False,
) -> list[str]:
    """Run the pilot over the labelled slice; report the D3-10 bars, D3-11
    thresholds, and the NFR-7 projection (plain table / ``--json``). With
    ``feedback=True``, mine manual corrections into exemplars + candidate rules
    (FR-C7) instead."""
    if feedback:
        return _run_feedback(config_path, json_output)
    if not labelled_path:
        raise click.ClickException(
            "pilot needs a labelled slice: 'pilot --labelled <path.json>'."
        )
    labelled = _load_labelled(labelled_path)

    cfg, conn = open_catalog(config_path)
    try:
        try:
            provider = llm.get_provider(cfg)
        except llm.LLMConfigError as exc:
            raise click.ClickException(str(exc)) from exc
        run_result = pilot_mod.run_pilot(conn, provider, labelled, cfg)
    finally:
        conn.close()

    payload = _payload(run_result, labelled, corpus_size)
    if json_output:
        return [json.dumps(payload)]
    return _render(payload)
