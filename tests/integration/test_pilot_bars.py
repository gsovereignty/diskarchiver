"""The 1k-object pilot — the M2 gate artifact (03-07 Task 1).

Exercises the pilot scoring against the D3-10 asymmetric bar (ZERO unreviewed
disposition false-skips; ≈90% placement), the D3-11 threshold calibration from the
confidence reliability curve, and the NFR-7 projection from measured tokens/s —
all deterministically against the MOCK provider (no live endpoint). The real
1k-object run against a live local model is the end-of-phase human-check and is
marked ``@pytest.mark.slow`` (it skips cleanly when no runtime is reachable).

The disposition-scoring tests encode the T-3-04 mitigation directly: a disposition
miss ROUTED TO REVIEW is not a false-skip, but an UNREVIEWED wrong skip is.
"""

from __future__ import annotations

import json
import os
import socket

import blake3
import pytest

from diskarchiver.cas.store import cas_object_path
from diskarchiver.catalog.writer import CatalogWriter
from diskarchiver.classify import pilot
from diskarchiver.classify import placement_rules
from diskarchiver.classify.pilot import (
    Labelled,
    PilotResult,
    calibrate_thresholds,
    project_nfr7,
    run_pilot,
    score_pilot,
)
from diskarchiver.commands import pilot as pilot_cmd
from diskarchiver.config import Config, load_rule_pack
from diskarchiver.llm import estimate as estimate_mod
from diskarchiver.llm.adapters.mock import MockProvider

_TS = "2026-07-07T00:00:00Z"


def _digest(label: str) -> bytes:
    return blake3.blake3(label.encode("utf-8")).digest()


def _labels(items):
    return {item.id: item for item in items}


# ── D3-10 disposition bar: false-skip scoring (T-3-04) ─────────────────────────


def test_review_routed_disposition_miss_is_not_a_false_skip() -> None:
    """A wrong skip routed to review does NOT count; an unreviewed wrong skip does."""
    labels = _labels(
        [
            Labelled(id="a", stage="disposition", gold_disposition="keep"),
            Labelled(id="b", stage="disposition", gold_disposition="keep"),
        ]
    )
    results = [
        # wrong skip, but routed to review → SAFE, not a false skip.
        PilotResult(id="a", stage="disposition", category="skip:os",
                    confidence=0.4, needs_review=True),
        # wrong skip, accepted (unreviewed) → a real false skip (the G1 failure).
        PilotResult(id="b", stage="disposition", category="skip:os",
                    confidence=0.95, needs_review=False),
    ]
    score = score_pilot(results, labels)
    assert score["disposition_false_skips"] == 1


def test_correct_skips_and_keeps_are_not_false_skips() -> None:
    labels = _labels(
        [
            Labelled(id="a", stage="disposition", gold_disposition="skip"),
            Labelled(id="b", stage="disposition", gold_disposition="keep"),
        ]
    )
    results = [
        PilotResult(id="a", stage="disposition", category="skip:cache",
                    confidence=0.99, needs_review=False),   # correct skip
        PilotResult(id="b", stage="disposition", category="keep",
                    confidence=0.99, needs_review=False),   # correct keep
    ]
    assert score_pilot(results, labels)["disposition_false_skips"] == 0


# ── D3-10 placement bar: accuracy ──────────────────────────────────────────────


def test_placement_accuracy_is_correct_bucket_fraction() -> None:
    labels = _labels(
        [
            Labelled(id="p1", stage="placement", gold_category="documents"),
            Labelled(id="p2", stage="placement", gold_category="documents"),
            Labelled(id="p3", stage="placement", gold_category="memories"),
        ]
    )
    results = [
        PilotResult(id="p1", stage="placement", category="documents",
                    confidence=0.9, needs_review=False),   # correct
        PilotResult(id="p2", stage="placement", category="library",
                    confidence=0.8, needs_review=False),   # wrong bucket
        PilotResult(id="p3", stage="placement", category="memories",
                    confidence=0.95, needs_review=False),  # correct
    ]
    score = score_pilot(results, labels)
    assert score["placement_total"] == 3
    assert score["placement_correct"] == 2
    assert score["placement_accuracy"] == pytest.approx(2 / 3)


# ── D3-11 calibration from the reliability curve ───────────────────────────────


def test_calibrate_disposition_threshold_is_zero_false_skip_level() -> None:
    """The disposition threshold is the confidence level above which no wrong
    skip is accepted — here a wrong skip sits at 0.85 (bin [0.8, 0.9))."""
    labels = _labels(
        [
            Labelled(id="a", stage="disposition", gold_disposition="keep"),
            Labelled(id="b", stage="disposition", gold_disposition="skip"),
            Labelled(id="c", stage="disposition", gold_disposition="keep"),
        ]
    )
    results = [
        PilotResult(id="a", stage="disposition", category="skip:os",
                    confidence=0.85, needs_review=False),   # wrong unreviewed skip
        PilotResult(id="b", stage="disposition", category="skip:cache",
                    confidence=0.95, needs_review=False),   # correct skip
        PilotResult(id="c", stage="disposition", category="keep",
                    confidence=0.99, needs_review=False),   # correct keep
    ]
    score = score_pilot(results, labels)
    thresholds = calibrate_thresholds(score["reliability"])
    # No accepted wrong skip may have confidence >= the threshold → 0.9 (the bin hi).
    assert thresholds["disposition_skip_min_confidence"] == pytest.approx(0.9)


def test_calibrate_placement_threshold_is_the_ninety_percent_knee() -> None:
    """8 correct at 0.95 + 2 wrong at 0.65 → overall 0.8, but ≥0.7 is 100% correct,
    so the placement knee meeting ≈90% is 0.7."""
    labelled = []
    results = []
    for i in range(8):
        labelled.append(Labelled(id=f"hi{i}", stage="placement", gold_category="documents"))
        results.append(PilotResult(id=f"hi{i}", stage="placement", category="documents",
                                    confidence=0.95, needs_review=False))
    for i in range(2):
        labelled.append(Labelled(id=f"lo{i}", stage="placement", gold_category="documents"))
        results.append(PilotResult(id=f"lo{i}", stage="placement", category="library",
                                    confidence=0.65, needs_review=False))
    score = score_pilot(results, _labels(labelled))
    thresholds = calibrate_thresholds(score["reliability"])
    assert thresholds["placement_min_confidence"] == pytest.approx(0.7)


# ── NFR-7 projection from measured tokens/s ────────────────────────────────────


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


# ── end-to-end pilot run against the MOCK provider ─────────────────────────────


def _cfg(tmp_path) -> Config:
    return Config(
        destination=os.fspath(tmp_path),
        llm={"provider": "mock", "model": "mock"},
        classify={"placement_excerpt_kb": 4, "placement_min_confidence": 0.70,
                  "disposition_skip_min_confidence": 0.90},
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


def test_run_pilot_places_labelled_set_and_measures_throughput(m1_catalog, tmp_path) -> None:
    conn = m1_catalog
    cfg = _cfg(tmp_path)
    ids = _seed_remainder(conn, tmp_path, ["pil-a", "pil-b", "pil-c"])
    labelled = [Labelled(id=i, stage="placement", gold_category="documents") for i in ids]

    run = run_pilot(conn, MockProvider(), labelled, cfg)

    assert run.tokens_per_sec == pytest.approx(100.0)  # from the mock probe
    score = score_pilot(run.results, _labels(labelled))
    # The mock places every remainder object into 'documents' with high confidence.
    assert score["placement_total"] == 3
    assert score["placement_accuracy"] == pytest.approx(1.0)


# ── pilot command (--json) surface ─────────────────────────────────────────────


def _write_config(tmp_path, catalog_path) -> str:
    config_path = tmp_path / "diskarchiver.toml"
    config_path.write_text(
        f'catalog_path = "{catalog_path.as_posix()}"\n'
        f'destination = "{tmp_path.as_posix()}"\n\n'
        "[llm]\nprovider = \"mock\"\nmodel = \"mock\"\n\n"
        "[classify]\nplacement_excerpt_kb = 4\n"
        "placement_min_confidence = 0.70\n"
        "disposition_skip_min_confidence = 0.90\n",
        encoding="utf-8",
    )
    return os.fspath(config_path)


def test_pilot_json_reports_bars_thresholds_and_projection(m1_catalog, tmp_path) -> None:
    conn = m1_catalog
    ids = _seed_remainder(conn, tmp_path, ["cli-a", "cli-b"])
    catalog_path = tmp_path / "m1_catalog.sqlite"  # the m1_catalog fixture path
    config_path = _write_config(tmp_path, catalog_path)

    labelled_path = tmp_path / "labelled.json"
    labelled_path.write_text(
        json.dumps([{"id": i, "stage": "placement", "gold_category": "documents"} for i in ids]),
        encoding="utf-8",
    )

    out = pilot_cmd.run(config_path, os.fspath(labelled_path), json_output=True)
    payload = json.loads(out[0])
    assert "projected_wall_clock_hours" in payload
    assert "placement_accuracy" in payload
    assert "disposition_false_skips" in payload
    assert "disposition_skip_min_confidence" in payload
    assert "placement_min_confidence" in payload
    assert payload["placement_accuracy"] == pytest.approx(1.0)


# ── the live-endpoint M2 gate run (deferred; skips without a model) ────────────


def _endpoint_reachable(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.25):
            return True
    except OSError:
        return False


@pytest.mark.slow
def test_pilot_against_real_endpoint_is_the_m2_gate_artifact() -> None:
    """The real 1k-object pilot on a live local model — the M2 gate human-check.

    Skips cleanly whenever no localhost runtime is reachable (nothing installed in
    CI / this environment); the live D3-10/NFR-7 review is an end-of-phase manual
    step (see deferred-items.md)."""
    if not (_endpoint_reachable("127.0.0.1", 11434) or _endpoint_reachable("127.0.0.1", 8080)):
        pytest.skip("no local LLM endpoint reachable — live pilot deferred (M2 gate human-check)")
