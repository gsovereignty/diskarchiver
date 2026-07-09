---
phase: quick-260709-n2p
verified: 2026-07-10T00:00:00Z
status: passed
score: 7/7 must-haves verified
overrides_applied: 0
---

# Quick Task 260709-n2p: Remove Human-Labelling / Label-Free M2 Gate Verification Report

**Phase Goal:** Remove the human-labelling requirement from the entire project and replace
the M2 classification gate with a label-free gate (NFR-7 projection + FR-C2 coverage +
taxonomy-fit + structural zero-unreviewed-skip + rule-agreement on the decidable SELECTION
subset), while keeping the human review-queue (`needs_review`) and FR-C7 mining intact, and
without disturbing the sanctioned `disposition` stage token / FR-C4 wire field (FR-C5
idempotency).

**Verified:** 2026-07-10T00:00:00Z
**Status:** passed
**Re-verification:** No — initial verification

## Goal Achievement

### Observable Truths

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | No gold-label REQUIREMENT anywhere in `src/`; `pilot` runs with no labelled input | ✓ VERIFIED | `grep -rInE 'gold_selection\|gold_category\|Labelled\|--labelled' src/` → zero hits. `src/diskarchiver/cli.py` pilot verb (L394-436) has only `--corpus-size`, `--feedback`, `--json` options — no `--labelled`. `src/diskarchiver/commands/pilot.py::run()` opens the live catalog and calls `pilot_mod.run_pilot`/`_payload` directly; no `_load_labelled`, no ClickException refusal path. |
| 2 | Label-free gate reports all five components on a live catalog | ✓ VERIFIED | `commands/pilot.py::_payload` assembles: `coverage_mod.tier1_coverage` (FR-C2), `coverage_mod.taxonomy_fit_report` (taxonomy-fit), `pilot_mod.structural_skip_check` (structural zero-unreviewed-skip), `pilot_mod.score_rule_agreement` (disposition-only rule-agreement), `pilot_mod.project_nfr7` (NFR-7). `test_pilot_json_reports_the_label_free_gate` asserts all keys present in `--json` output and asserts absence of gold/placement-agreement keys. |
| 3 | Placement has NO rule-agreement component; `_REMAINDER_SQL` guarantees the placement decidable subset is structurally empty | ✓ VERIFIED | `src/diskarchiver/llm/batch.py::_REMAINDER_SQL` (L140-156) selects only hashes with `NOT EXISTS (... p.stage='placement' AND p.tier='rule' ...)` — so Tier-2 placement is only ever run on hashes lacking a rule placement row; no hash can carry both. `classify/pilot.py::score_rule_agreement` takes no `stage` param, is docstring-explicit ("no placement branch"), and `test_score_rule_agreement_measures_llm_vs_rule_on_decidable_subset` asserts `"placement_agreement_rate" not in score`. |
| 4 | `calibrate_thresholds` derives `selection_skip_min_confidence` from the selection curve; pins `placement_min_confidence` to `tier2.DEFAULT_PLACEMENT_MIN_CONFIDENCE` | ✓ VERIFIED | `classify/pilot.py::calibrate_thresholds` (L231-259): `selection_skip_min_confidence` = max `hi` of bins with `disagree_false_skips > 0` (0.0 if none); `placement_min_confidence` is hard-set to `tier2.DEFAULT_PLACEMENT_MIN_CONFIDENCE`, never derived from any curve. Confirmed by `test_calibrate_placement_threshold_is_the_pinned_conservative_default` (curve loaded with disagreements at every bin still yields the pinned default) and `test_calibrate_selection_threshold_is_the_zero_false_skip_level`. |
| 5 | `needs_review` routing + `feedback/miner.py` intact; `disposition` wire token + FR-C4/FR-C5 unchanged; `test_prompt_version_supersede.py` passes | ✓ VERIFIED | `src/diskarchiver/feedback/miner.py` exists; `grep -n needs_review src/diskarchiver/classify/tier2.py` → 4 hits (routing logic intact). SPEC.md L442 FR-C4 "on-wire JSON key remains `disposition`" note and L444 FR-C5 idempotency wording untouched (confirmed via `git show b3a5705 -- SPEC.md` — no diff hunk touches those lines). `uv run pytest tests/unit/test_prompt_version_supersede.py -q` → 6 passed. |
| 6 | SPEC.md states no human labelling anywhere; M2 gate + FR-C3/NFR-7/OR-6/FR-C6-OR-1 reframed | ✓ VERIFIED | `grep -n "no human labelling" SPEC.md` → L187 hit. `grep -ciE 'rule-agreement\|decidable subset\|taxonomy-fit' SPEC.md` → 10 hits (≥3 required). §15 M2 row (L1267), FR-C3 (L424, L436), NFR-7 traceability (L1363), OR-6 (L1571-1589), and the OR-1 "hand-labelled ground-truth" mention (L1522-1523, reframed to EXIF/derivative-agreement, no hand-labelling) all rewritten. `grep -inE 'hand-labelled ground-truth\|human-labelled ground truth\|1k-object pilot with human-labelled' SPEC.md \| grep -v unlabelled` → zero hits. FR-C6's unrelated "unlabelled images" phrase (L446) survives untouched. |
| 7 | `ruff check .` clean; `uv run pytest -m "not slow" -q` green | ✓ VERIFIED | `uv run ruff check .` → "All checks passed!". `uv run pytest -m "not slow" -q` → `518 passed, 4 skipped, 8 deselected` (confirmed on 2 separate runs; a single earlier run showed 1 flaky failure in `tests/integration/test_scale_bench.py::test_dupes_under_30s_at_10m_rows`, a pre-existing wall-clock timing benchmark from phase 02-15, unrelated to this task's files — re-ran in isolation and passed at 82.71s with no changes; not a regression from this task). |

**Score:** 7/7 truths verified

### Required Artifacts

| Artifact | Expected | Status | Details |
|----------|----------|--------|---------|
| `src/diskarchiver/classify/pilot.py` | Label-free gate: `score_rule_agreement`, `structural_skip_check`, `calibrate_thresholds`; `Labelled`/`gold_selection`/`gold_category` deleted | ✓ VERIFIED | All three functions present with correct signatures/behavior (read above). `Labelled`, `_is_correct`, `_is_false_skip`, `gold_selection`, `gold_category` absent from the file (confirmed via read + grep). `import diskarchiver.classify.pilot` succeeds (module has no dangling references). |
| `src/diskarchiver/commands/pilot.py` | pilot verb runs label-free gate against live catalog; no `--labelled`; keeps `--feedback` | ✓ VERIFIED | `run()` signature has no `labelled_path`; `_run_feedback`/FR-C7 branch present and unchanged in intent; `_payload` calls all five component scorers. |
| `SPEC.md` | §15 M2 row + FR-C3/NFR-7/FR-C6/OR-6 rewritten; "no human labelling" statement | ✓ VERIFIED | Confirmed via direct read + git diff of commit b3a5705. |
| `tests/integration/test_pilot_bars.py` | Label-free gate tests: disposition rule-agreement, structural skip-check, calibration, taxonomy-fit, NFR-7, `@slow` live gate | ✓ VERIFIED | All test functions present and pass (read above); `@pytest.mark.slow` live-endpoint test present and skips cleanly with no reachable endpoint. |

### Key Link Verification

| From | To | Via | Status | Details |
|------|-----|-----|--------|---------|
| `src/diskarchiver/cli.py` | `src/diskarchiver/commands/pilot.py` | pilot verb dispatch (no labelled_path arg) | ✓ WIRED | `from .commands import pilot as impl` (L427); `impl.run(ctx.obj[...], json_output=, corpus_size=, feedback=)` — no labelled_path arg. |
| `src/diskarchiver/commands/pilot.py` | `src/diskarchiver/classify/pilot.py` | label-free scorer calls | ✓ WIRED | `pilot_mod.structural_skip_check(...)`, `pilot_mod.score_rule_agreement(conn)`, `pilot_mod.calibrate_thresholds(...)` all called in `_payload`. |
| `src/diskarchiver/classify/pilot.py` | classifications table (`tier='rule'` vs `tier='llm'`) | decidable-subset SQL comparing rule vs LLM verdict at disposition | ✓ WIRED | `_DISPOSITION_RULE_SQL`/`_DISPOSITION_LLM_SQL` both filter `stage='disposition'` and `tier='rule'`/`tier='llm'` respectively; `score_rule_agreement` joins them by hash. |

### Anti-Patterns Found

None. No `TBD`/`FIXME`/`XXX`/`TODO`/`HACK`/`PLACEHOLDER` markers in any of the four modified
source/test files. No stub returns or empty handlers found.

### Requirements Coverage

| Requirement | Source Plan | Description | Status | Evidence |
|--------------|------------|--------------|--------|----------|
| FR-C3 | 260709-n2p-PLAN | Tier-2 local-LLM classification, label-free validation | ✓ SATISFIED | SPEC.md L424/L436 reframed; scorer implements selection-only rule-agreement. |
| NFR-7 | 260709-n2p-PLAN | Compute ceiling, projection from measured tokens/s | ✓ SATISFIED | `project_nfr7` unchanged/reused; SPEC.md NFR-7 prose + traceability row reframed. |
| FR-C6 | 260709-n2p-PLAN | Vision-assisted classification; hand-labelled mention reframed | ✓ SATISFIED | "unlabelled images" phrase (unrelated) intact; the actual hand-labelled-ground-truth mention was in OR-1, correctly reframed. |
| FR-C2 | 260709-n2p-PLAN | Tier-1 coverage ≥80% | ✓ SATISFIED | `coverage.tier1_coverage` reused unchanged as component 2 of the gate. |
| FR-C7 | 260709-n2p-PLAN | Feedback loop / correction mining | ✓ SATISFIED | `feedback/miner.py` + `pilot --feedback` path unchanged and tested. |

No orphaned requirements — this quick task's scope (`requirements:` frontmatter) matches its
narrow purpose; it does not claim to fully close the M2 phase requirements (the live-endpoint
run remains a deferred human step per `deferred-items.md`, consistent with prior 03-VERIFICATION.md).

### Human Verification Required

None for this quick task's scope. The actual live-endpoint M2 gate run (real local LLM
producing real rule/LLM disposition rows) remains a pre-existing deferred human-check
(documented in `deferred-items.md` §03-06/03-07, unchanged in nature by this task — this
task only removed the labelling requirement from that deferred step's instructions). This
was already the documented state before this quick task and is not a new gap it introduces.

### Gaps Summary

No gaps. All seven observable truths, all four required artifacts, and all three key links
verified directly against the codebase (not SUMMARY.md prose). `ruff check .` is clean and
the full non-slow test suite is green (518 passed, 4 skipped, 8 deselected) on repeated runs.
The one initially-observed test failure (`test_dupes_under_30s_at_10m_rows`, a phase-02-15
wall-clock timing benchmark unrelated to any file this task touched) was confirmed flaky by
isolated re-run and by a second full-suite pass — not a regression introduced by this task.

---

_Verified: 2026-07-10T00:00:00Z_
_Verifier: Claude (gsd-verifier)_
