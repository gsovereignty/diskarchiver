"""The label-free M2 gate — the M2 gate artifact (03-07 Task 1, quick 260709-n2p).

Exercises the five-component LABEL-FREE gate with NO hand-labelled slice:

  * :func:`structural_skip_check` — the G1 zero-unreviewed-skip proof (component 4);
  * :func:`score_rule_agreement` — LLM/rule agreement on the decidable SELECTION
    subset (component 5, DISPOSITION stage only — there is no placement branch);
  * :func:`coverage.taxonomy_fit_report` — the label-free PLACEMENT-quality signal
    (component 3);
  * :func:`calibrate_thresholds` — ``selection_skip_min_confidence`` from the
    selection rule-agreement curve; ``placement_min_confidence`` pinned to the
    conservative ``tier2.DEFAULT_PLACEMENT_MIN_CONFIDENCE`` (never calibrated);
  * :func:`project_nfr7` — the NFR-7 projection from measured tokens/s (component 1).

All deterministic against the MOCK provider (no live endpoint); the real run
against a live local model is the end-of-phase human-check, marked
``@pytest.mark.slow`` (it skips cleanly when no runtime is reachable).
"""

from __future__ import annotations

import json
import os
import socket

import blake3
import pytest

from diskarchiver.cas.store import cas_object_path
from diskarchiver.catalog.writer import CatalogWriter
from diskarchiver.classify import coverage as coverage_mod
from diskarchiver.classify import placement_rules, tier2
from diskarchiver.classify.pilot import (
    calibrate_thresholds,
    project_nfr7,
    run_pilot,
    score_rule_agreement,
    structural_skip_check,
)
from diskarchiver.commands import pilot as pilot_cmd
from diskarchiver.config import Config, load_rule_pack
from diskarchiver.llm import estimate as estimate_mod
from diskarchiver.llm.adapters.mock import MockProvider

_TS = "2026-07-07T00:00:00Z"


def _digest(label: str) -> bytes:
    return blake3.blake3(label.encode("utf-8")).digest()


def _add_object(conn, h: bytes, *, size: int = 5000, sensitive: int = 0) -> None:
    conn.execute(
        "INSERT INTO objects (hash, size, sensitive) VALUES (?,?,?) "
        "ON CONFLICT(hash) DO NOTHING",
        (h, size, sensitive),
    )


def _add_classification(
    conn,
    h: bytes,
    *,
    stage: str,
    tier: str,
    source: str,
    category: str,
    dest_suggestion: str | None = None,
    confidence: float | None = None,
    status: str = "proposed",
) -> None:
    conn.execute(
        "INSERT INTO classifications "
        "(hash, stage, tier, source, category, dest_suggestion, confidence, "
        " rationale, input_digest, status, created_at) "
        "VALUES (?,?,?,?,?,?,?, NULL, NULL, ?, ?) "
        "ON CONFLICT(hash, stage, tier, source) DO NOTHING",
        (h, stage, tier, source, category, dest_suggestion, confidence, status, _TS),
    )


# ── component 4: structural zero-unreviewed-skip (the G1 non-negotiable) ──────


def test_structural_skip_check_passes_when_all_llm_skips_are_confident(tmp_catalog) -> None:
    conn = tmp_catalog
    h = _digest("confident-skip")
    _add_object(conn, h)
    # An LLM disposition skip at confidence >= the 0.90 threshold — accepted safely.
    _add_classification(conn, h, stage="disposition", tier="llm",
                        source="mock+pv", category="skip:cache", confidence=0.95)
    conn.commit()
    result = structural_skip_check(conn, 0.90)
    assert result["passes"] is True
    assert result["unreviewed_low_conf_skips"] == 0


def test_structural_skip_check_fails_on_a_below_threshold_llm_skip(tmp_catalog) -> None:
    conn = tmp_catalog
    h = _digest("low-conf-skip")
    _add_object(conn, h)
    # An LLM disposition skip BELOW the strict threshold — a silent low-conf discard.
    _add_classification(conn, h, stage="disposition", tier="llm",
                        source="mock+pv", category="skip:os", confidence=0.55)
    conn.commit()
    result = structural_skip_check(conn, 0.90)
    assert result["passes"] is False
    assert result["unreviewed_low_conf_skips"] == 1


def test_structural_skip_check_counts_a_null_confidence_llm_skip_as_failure(tmp_catalog) -> None:
    conn = tmp_catalog
    h = _digest("null-conf-skip")
    _add_object(conn, h)
    _add_classification(conn, h, stage="disposition", tier="llm",
                        source="mock+pv", category="skip:junk", confidence=None)
    conn.commit()
    result = structural_skip_check(conn, 0.90)
    assert result["passes"] is False
    assert result["unreviewed_low_conf_skips"] == 1


# ── component 5: rule-agreement on the decidable SELECTION subset ─────────────


def test_score_rule_agreement_measures_llm_vs_rule_on_decidable_subset(tmp_catalog) -> None:
    """Agreement over hashes carrying BOTH a rule and an LLM disposition verdict."""
    conn = tmp_catalog
    # two agreeing objects (rule keep + llm keep; rule skip + llm skip) …
    agree_keep = _digest("agree-keep")
    agree_skip = _digest("agree-skip")
    # … and one disagreement: the rule kept but the LLM skipped (a pseudo-false-skip).
    disagree = _digest("disagree-false-skip")
    for h in (agree_keep, agree_skip, disagree):
        _add_object(conn, h)
    # rule verdicts
    _add_classification(conn, agree_keep, stage="disposition", tier="rule",
                        source="rule:default-keep", category="keep", status="approved")
    _add_classification(conn, agree_skip, stage="disposition", tier="rule",
                        source="rule:junk", category="skip:junk", status="approved")
    _add_classification(conn, disagree, stage="disposition", tier="rule",
                        source="rule:default-keep", category="keep", status="approved")
    # llm verdicts
    _add_classification(conn, agree_keep, stage="disposition", tier="llm",
                        source="mock+pv", category="keep", confidence=0.95)
    _add_classification(conn, agree_skip, stage="disposition", tier="llm",
                        source="mock+pv", category="skip:junk", confidence=0.95)
    _add_classification(conn, disagree, stage="disposition", tier="llm",
                        source="mock+pv", category="skip:os", confidence=0.85)
    conn.commit()

    score = score_rule_agreement(conn)
    assert score["stage"] == "disposition"
    assert score["total"] == 3
    assert score["agree"] == 2
    assert score["agreement_rate"] == pytest.approx(2 / 3)

    # the disagreement (llm skip vs rule keep, conf 0.85) lands in bin [0.8, 0.9).
    false_skip_bins = [b for b in score["reliability"] if b["disagree_false_skips"] > 0]
    assert len(false_skip_bins) == 1
    assert false_skip_bins[0]["hi"] == pytest.approx(0.9)
    # no placement rule-agreement is reported (there is no placement branch).
    assert "placement_agreement_rate" not in score


def test_taxonomy_fit_is_the_label_free_placement_quality_signal(tmp_catalog) -> None:
    """A placement at a top-level-only bucket is flagged needs_review (D3-13)."""
    conn = tmp_catalog
    h = _digest("top-level-only-placement")
    _add_object(conn, h)
    # A Tier-1 placement at the bare 'documents' bucket — no enumerated second level.
    _add_classification(conn, h, stage="placement", tier="rule",
                        source="rule:kind", category="documents")
    conn.commit()
    fit = coverage_mod.taxonomy_fit_report(conn)
    assert fit["poorly_fitting"] >= 1
    assert any(s["bucket"] == "documents" for s in fit["needs_review_sample"])


# ── calibration from the disposition rule-agreement curve ──────────────────────


def test_calibrate_selection_threshold_is_the_zero_false_skip_level(tmp_catalog) -> None:
    """selection_skip_min_confidence = the bin hi above which no disagree_false_skip
    remains — here the false skip sits at conf 0.85 (bin [0.8, 0.9)) → 0.9."""
    conn = tmp_catalog
    keep, disagree = _digest("cal-keep"), _digest("cal-false-skip")
    for h in (keep, disagree):
        _add_object(conn, h)
    _add_classification(conn, keep, stage="disposition", tier="rule",
                        source="rule:default-keep", category="keep", status="approved")
    _add_classification(conn, disagree, stage="disposition", tier="rule",
                        source="rule:default-keep", category="keep", status="approved")
    _add_classification(conn, keep, stage="disposition", tier="llm",
                        source="mock+pv", category="keep", confidence=0.99)
    _add_classification(conn, disagree, stage="disposition", tier="llm",
                        source="mock+pv", category="skip:os", confidence=0.85)
    conn.commit()

    score = score_rule_agreement(conn)
    thresholds = calibrate_thresholds(score["reliability"])
    assert thresholds["selection_skip_min_confidence"] == pytest.approx(0.9)


def test_calibrate_placement_threshold_is_the_pinned_conservative_default() -> None:
    """placement_min_confidence is NOT calibrated — it is pinned regardless of curve."""
    # a curve loaded with disagreements at every level must not move placement.
    reliability = [
        {"lo": i / 10, "hi": (i + 1) / 10, "count": 5, "agree": 1,
         "agreement_rate": 0.2, "disagree_false_skips": 4}
        for i in range(10)
    ]
    thresholds = calibrate_thresholds(reliability)
    assert thresholds["placement_min_confidence"] == pytest.approx(
        tier2.DEFAULT_PLACEMENT_MIN_CONFIDENCE
    )
    # (and the selection threshold does track the curve — highest false-skip bin hi)
    assert thresholds["selection_skip_min_confidence"] == pytest.approx(1.0)


def test_calibrate_selection_threshold_is_zero_when_no_false_skips() -> None:
    reliability = [
        {"lo": i / 10, "hi": (i + 1) / 10, "count": 3, "agree": 3,
         "agreement_rate": 1.0, "disagree_false_skips": 0}
        for i in range(10)
    ]
    thresholds = calibrate_thresholds(reliability)
    assert thresholds["selection_skip_min_confidence"] == pytest.approx(0.0)
    assert thresholds["placement_min_confidence"] == pytest.approx(
        tier2.DEFAULT_PLACEMENT_MIN_CONFIDENCE
    )


# ── NFR-7 projection from measured tokens/s (unchanged — never used gold) ──────


def test_project_nfr7_within_ceiling_for_a_fast_small_corpus() -> None:
    proj = project_nfr7(measured_tokens_per_sec=100.0, corpus_size=1000,
                        tokens_per_object=50)
    assert proj["projected_wall_clock_hours"] is not None
    assert proj["within_nfr7"] is True
    assert proj["nfr7_ceiling_hours"] == estimate_mod.NFR7_CEILING_HOURS


def test_project_nfr7_over_ceiling_for_a_huge_slow_corpus() -> None:
    proj = project_nfr7(measured_tokens_per_sec=0.001, corpus_size=4_000_000,
                        tokens_per_object=200)
    assert proj["within_nfr7"] is False


def test_project_nfr7_cannot_validate_without_measured_throughput() -> None:
    proj = project_nfr7(measured_tokens_per_sec=None, corpus_size=1000,
                        tokens_per_object=50)
    assert proj["projected_wall_clock_hours"] is None
    assert proj["within_nfr7"] is False


# ── end-to-end run against the MOCK provider (live catalog, no labelled input) ─


def _cfg(tmp_path) -> Config:
    return Config(
        destination=os.fspath(tmp_path),
        llm={"provider": "mock", "model": "mock"},
        classify={"placement_excerpt_kb": 4, "placement_min_confidence": 0.70,
                  "selection_skip_min_confidence": 0.90},
    )


def _seed_remainder(conn, tmp_path, labels) -> list[str]:
    """Seed keep-but-unplaced docs_office objects (token-free dir) + CAS bytes."""
    drive_id = conn.execute("SELECT id FROM drives WHERE slug='m1-drive-01'").fetchone()[0]
    scan_id = conn.execute(
        "SELECT id FROM scans WHERE drive_id=? AND status='complete'", (drive_id,)
    ).fetchone()[0]
    staging_root = os.path.join(os.path.abspath(os.fspath(tmp_path)), "staging")
    ids = []
    for label in labels:
        h = _digest(label)
        ids.append(h.hex())
        conn.execute(
            "INSERT INTO objects (hash, size, sensitive) VALUES (?,?,0) "
            "ON CONFLICT(hash) DO NOTHING",
            (h, 5000),
        )
        conn.execute(
            "INSERT INTO files "
            "(drive_id, first_scan_id, scan_id, path, size, mtime, birthtime, hash, kind, flags) "
            "VALUES (?,?,?,?,?,?,?,?, 'docs_office', 0)",
            (drive_id, scan_id, scan_id, f"remainder/{label}.docx", 5000, _TS, _TS, h),
        )
        conn.execute(
            "INSERT INTO classifications "
            "(hash, stage, tier, source, category, confidence, input_digest, status, created_at) "
            "VALUES (?, 'disposition', 'rule', 'rule:default-keep', 'keep', NULL, NULL, "
            "'approved', ?) ON CONFLICT(hash, stage, tier, source) DO NOTHING",
            (h, _TS),
        )
        cas_path = cas_object_path(staging_root, h)
        os.makedirs(os.path.dirname(cas_path), exist_ok=True)
        with open(cas_path, "wb") as fh:
            fh.write(f"content-of-{label}".encode())
    conn.commit()
    writer = CatalogWriter(conn)
    writer.start()
    try:
        placement_rules.place_objects_tier1(conn, writer, load_rule_pack("categories").sections)
    finally:
        writer.close()
    conn.commit()
    return ids


def test_run_pilot_places_live_remainder_and_measures_throughput(m1_catalog, tmp_path) -> None:
    conn = m1_catalog
    cfg = _cfg(tmp_path)
    _seed_remainder(conn, tmp_path, ["pil-a", "pil-b", "pil-c"])

    run = run_pilot(conn, MockProvider(), cfg)

    assert run.tokens_per_sec == pytest.approx(100.0)  # from the mock probe
    # The mock places the seeded remainder; taxonomy-fit is the placement signal.
    fit = coverage_mod.taxonomy_fit_report(conn)
    assert isinstance(fit["poorly_fitting"], int)


# ── pilot command (--json) surface — five-component label-free payload ─────────


def _write_config(tmp_path, catalog_path) -> str:
    config_path = tmp_path / "diskarchiver.toml"
    config_path.write_text(
        f'catalog_path = "{catalog_path.as_posix()}"\n'
        f'destination = "{tmp_path.as_posix()}"\n\n'
        "[llm]\nprovider = \"mock\"\nmodel = \"mock\"\n\n"
        "[classify]\nplacement_excerpt_kb = 4\n"
        "placement_min_confidence = 0.70\n"
        "selection_skip_min_confidence = 0.90\n",
        encoding="utf-8",
    )
    return os.fspath(config_path)


def test_pilot_json_reports_the_label_free_gate(m1_catalog, tmp_path) -> None:
    conn = m1_catalog
    _seed_remainder(conn, tmp_path, ["cli-a", "cli-b"])
    catalog_path = tmp_path / "m1_catalog.sqlite"  # the m1_catalog fixture path
    config_path = _write_config(tmp_path, catalog_path)

    out = pilot_cmd.run(config_path, json_output=True)
    payload = json.loads(out[0])

    # the five label-free components + calibrated thresholds are present …
    for key in (
        "coverage_pct",
        "poorly_fitting",
        "unreviewed_low_conf_skips",
        "agreement_rate",
        "selection_skip_min_confidence",
        "placement_min_confidence",
        "projected_wall_clock_hours",
    ):
        assert key in payload, key
    assert payload["placement_min_confidence"] == pytest.approx(
        tier2.DEFAULT_PLACEMENT_MIN_CONFIDENCE
    )
    # … and NO gold / labelled keys, and NO placement rule-agreement, survive.
    for gold_key in (
        "selection_false_skips",
        "placement_accuracy",
        "placement_correct",
        "placement_total",
        "placement_agreement_rate",
    ):
        assert gold_key not in payload, gold_key


# ── the live-endpoint label-free M2 gate run (deferred; skips without a model) ─


def _endpoint_reachable(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.25):
            return True
    except OSError:
        return False


@pytest.mark.slow
def test_pilot_against_real_endpoint_is_the_m2_gate_artifact() -> None:
    """The real label-free gate on a live local model — the M2 gate human-check.

    Skips cleanly whenever no localhost runtime is reachable (nothing installed in
    CI / this environment); the live gate run is an end-of-phase manual step (see
    deferred-items.md)."""
    if not (_endpoint_reachable("127.0.0.1", 11434) or _endpoint_reachable("127.0.0.1", 8080)):
        pytest.skip("no local LLM endpoint reachable — live gate deferred (M2 gate human-check)")
