---
phase: quick-260709-n2p
plan: 01
subsystem: classification (M2 gate)
tags: [classification, m2-gate, label-free, pilot, spec, nfr-7]
requires: [classify/coverage.py, llm/batch.py::_REMAINDER_SQL, llm/estimate.py, classify/tier2.py, classify/tree_verdict.py]
provides: [label-free-m2-gate, score_rule_agreement, structural_skip_check, calibrate_thresholds]
affects: [SPEC.md, pilot verb, 03-HUMAN-UAT.md, deferred-items.md]
tech-stack:
  added: []
  patterns: [read-only-catalog-scorer, rule-as-pseudo-ground-truth, selection-only-rule-agreement, pinned-conservative-placement-threshold]
key-files:
  created: []
  modified:
    - SPEC.md
    - src/diskarchiver/classify/pilot.py
    - src/diskarchiver/commands/pilot.py
    - src/diskarchiver/cli.py
    - tests/integration/test_pilot_bars.py
    - .planning/phases/03-classification-m2/03-HUMAN-UAT.md
    - .planning/phases/03-classification-m2/deferred-items.md
decisions:
  - "Rule-agreement is SELECTION (disposition) ONLY; placement quality is judged by taxonomy-fit because _REMAINDER_SQL makes the placement decidable subset structurally empty."
  - "selection_skip_min_confidence is calibrated from the disposition rule-agreement reliability curve; placement_min_confidence is pinned to tier2.DEFAULT_PLACEMENT_MIN_CONFIDENCE (0.70), never derived from a curve (FR-P6: misplacements cheap/recoverable)."
  - "needs_review routing + feedback/miner.py (G5 human-review loop) kept intact — they are NOT labelling; only the hand-labelled gold set was removed."
metrics:
  duration: ~40 min
  completed: 2026-07-09
  tasks: 4
  files: 7
---

# Phase quick-260709-n2p: Remove Human-Labelling / Label-Free M2 Gate Summary

Removed the hand-labelled gold-set requirement project-wide and replaced the M2
classification gate with the five-component label-free gate judged on a live
localhost run — the deterministic Tier-1 rule is the pseudo-ground-truth for
selection rule-agreement, and placement quality is judged by taxonomy-fit — while
keeping the `needs_review` review queue and FR-C7 correction mining (the G5 human
loop) fully intact.

## What Changed

**The label-free M2 gate = five components on a real localhost run:**
1. NFR-7 projection (reused `pilot.project_nfr7` / `estimate.py`, unchanged).
2. FR-C2 coverage (reused `coverage.tier1_coverage`).
3. Taxonomy-fit — the label-free PLACEMENT-quality signal (reused
   `coverage.taxonomy_fit_report`).
4. Structural zero-unreviewed-skip — NEW `pilot.structural_skip_check`: proves no
   LLM `skip:*` disposition verdict was accepted below `selection_skip_min_confidence`,
   without knowing the "right" answer (the G1 non-negotiable).
5. Selection rule-agreement on the decidable subset — NEW `pilot.score_rule_agreement`:
   DISPOSITION STAGE ONLY, on hashes carrying BOTH a `tier='rule'` and a `tier='llm'`
   disposition verdict, the fraction where the LLM agrees with the rule.

**Task 1 (SPEC.md):** rewrote the §15 M2 milestone row, FR-C3, NFR-7 prose + the
FR-C3/NFR-7 traceability rows, OR-6, and the OR-1 hand-labelled mention to the
label-free gate; added the global "no human labelling" statement near DD-6.
FR-C4 on-wire `disposition` key note + FR-C5 idempotency left byte-stable.

**Task 2 (`classify/pilot.py`):** deleted the gold-set machinery (`Labelled`,
`_is_correct`, `_is_false_skip`, `score_pilot`, `_collect_results`, `PilotResult`,
`PLACEMENT_TARGET_ACCURACY`); added `structural_skip_check` + `score_rule_agreement`;
restructured `calibrate_thresholds` so the selection curve feeds
`selection_skip_min_confidence` and `placement_min_confidence` is pinned to
`tier2.DEFAULT_PLACEMENT_MIN_CONFIDENCE`; `run_pilot` lost its `labelled` param;
`project_nfr7` unchanged.

**Task 3 (`commands/pilot.py`, `cli.py`, tests):** dropped `_load_labelled` + the
labelled-slice refusal + the `--labelled` CLI option; `_payload` now assembles the
five-component gate from the live catalog; `_render` prints five PASS/FAIL lines;
the `--feedback` FR-C7 path is unchanged. Test module replaced with label-free
tests (structural skip-check, disposition rule-agreement, taxonomy-fit placement
signal, pinned placement threshold, five-component `--json` payload with no gold
keys and no `placement_agreement_rate`).

**Task 4 (active gate docs):** `03-HUMAN-UAT.md` Test 1 and `deferred-items.md`
03-07 rewritten to the label-free gate (no labelled slice). Historical records
(`03-VERIFICATION.md`, prior SUMMARYs, `research/*.md`) left untouched.

## Key Design Points (plan-checker fixes honored)

- **No placement rule-agreement scorer.** `llm/batch.py::_REMAINDER_SQL` only routes
  objects with NO `tier='rule'` placement row to Tier-2, so no hash ever carries both
  a rule and an LLM placement row — a placement rule-agreement scorer would always
  measure the empty set. `score_rule_agreement` takes no `stage` param and has no
  placement branch; placement quality is judged by `taxonomy_fit_report`.
- **Calibration wiring is explicit.** `selection_skip_min_confidence` is derived from
  the selection reliability curve (`hi` of the highest bin still holding a
  `disagree_false_skips`); `placement_min_confidence` is pinned to the conservative
  default (0.70), documented inline so the two curves cannot be crossed.

## Deviations from Plan

None - plan executed exactly as written. (Also removed the now-dead `PilotResult`
dataclass and `PLACEMENT_TARGET_ACCURACY` constant that the plan flagged as optional
cleanup — no behavior change.)

## Verification

- `grep -rnE "gold_selection|gold_category|labelled_path|class Labelled|Labelled\(|--labelled|_load_labelled" src/` → no hits.
- `feedback/miner.py` present; `needs_review` present in `classify/tier2.py`.
- Sanctioned FR-C4 on-wire `disposition` key + FR-C5 idempotency untouched (no ADATA re-run).
- Zero new dependencies.
- `ruff check .` → `All checks passed!`
- `uv run pytest -m "not slow" -q` → `518 passed, 4 skipped, 8 deselected`.

## Downstream Note (out of scope)

ROADMAP Phase-3 Success Criterion #4 still references the old labelled pilot — NOT
edited here (ROADMAP is out of scope for this quick task). Update it when Phase 3 is
next touched.

## Self-Check: PASSED
