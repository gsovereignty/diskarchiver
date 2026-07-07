---
phase: 03-classification-m2
plan: 07
subsystem: classification
tags: [pilot, m2-gate, nfr-7, fr-c7, fr-c4, d3-10, d3-11, reliability-curve, feedback-loop, exemplars, candidate-rules]

# Dependency graph
requires:
  - phase: 03-classification-m2
    plan: 05
    provides: "classify/tier2.run_tier2 full two-stage pass (resumable, idempotent, keep-default/review routing); DEFAULT_PLACEMENT_MIN_CONFIDENCE; llm/batch selection+packer"
  - phase: 03-classification-m2
    plan: 06
    provides: "llm/estimate.py FR-C8 projection math (project_wall_clock_hours, NFR7_CEILING_HOURS, run_caps_from_config, estimate_run); real OpenAI-compat/Ollama adapters + get_provider"
  - phase: 03-classification-m2
    plan: 04
    provides: "llm/ provider layer + MockProvider; render_prompt + prompt_version (exemplar slot); retry ladder"
provides:
  - "classify/pilot.py — run_pilot (labelled slice through the real Tier-2 pipeline, resumable, measured tokens/s), score_pilot (D3-10 asymmetric bars + confidence reliability curve), calibrate_thresholds (two D3-11 thresholds from the curve), project_nfr7 (full-corpus wall-clock vs the 336h ceiling, reuses estimate math)"
  - "commands/pilot.py + cli.py — `pilot --labelled` (D3-10 bars + calibrated D3-11 thresholds + NFR-7 projection, --json) and `pilot --feedback` (FR-C7 miner surface)"
  - "feedback/miner.py — mine_corrections: capped(<=8), coverage-balanced, deterministic exemplar block + candidate Tier-1 rule proposals (kind/path signals), read-only over tier='manual'"
affects: [gate2-placement-m3, watch-ingest-m6, taxonomy-freeze]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "The pilot scores WHAT THE PIPELINE DID (PilotResult records) against gold Labelled answers, keeping the D3-10 pass/fail bars ungameable: an unreviewed wrong disposition-skip is a false-skip; a review-routed miss is structurally excluded (recorded as keep / needs_review) — T-3-04"
    - "Two thresholds are CALIBRATED from the reliability curve, never pinned: disposition_skip_min_confidence = the hi of the highest bin still holding a false-skip (zero-false-skip level); placement_min_confidence = the lowest cut where cumulative placement accuracy meets ~90% (the knee)"
    - "project_nfr7 reuses estimate.project_wall_clock_hours with the pilot's MEASURED tokens/s (from Provider.probe) — an un-probed provider yields None and within_nfr7=False (refused, never assumed to pass)"
    - "FR-C7 miner is a read-only query over classifications tier='manual' (RESEARCH A6 — no new table); exemplars round-robin across buckets so a dominant bucket never crowds the block; candidate rules are proposals only when a signal maps to ONE bucket with >= MIN_RULE_SUPPORT distinct objects"

key-files:
  created:
    - src/diskarchiver/classify/pilot.py
    - src/diskarchiver/commands/pilot.py
    - src/diskarchiver/feedback/__init__.py
    - src/diskarchiver/feedback/miner.py
    - tests/integration/test_pilot_bars.py
    - tests/unit/test_feedback_miner.py
  modified:
    - src/diskarchiver/cli.py

key-decisions:
  - "run_pilot delegates to the real tier2.run_tier2 (inheriting its per-batch commit resumability + idempotency) then reads back the recorded verdicts to build PilotResult records — the pilot exercises exactly the production path, not a parallel one"
  - "Scoring separates pipeline output (PilotResult) from gold answers (Labelled/labels map), so score_pilot/calibrate_thresholds are pure and unit-testable independent of the catalog; run_pilot supplies the records from a real run"
  - "Calibrated thresholds are NOT auto-written to diskarchiver.toml from a mock run (that would bake misleading placeholder-derived numbers into the user's config). The pilot reports them; applying them to [classify] after a REAL pilot is a documented deferred user step (deferred-items.md)"
  - "pilot --feedback surfaces the FR-C7 miner (no new cli verb, per the plan); the miner writes nothing — candidate rules are proposals a human approves into categories.toml (§8.6.1, T-3-SC)"

patterns-established:
  - "Pilot/feedback both follow the M0/M1 read-only report shape: open_catalog (RW, migrate) → close → read via db.connect_readonly → plain table / --json"

requirements-completed: [FR-C7]

# Metrics
duration: ~50min
completed: 2026-07-07
---

# Phase 3 Plan 07: 1k-object pilot (M2 gate) + FR-C7 feedback loop Summary

**Delivered the pilot harness that runs a labelled slice through the real Tier-2 pipeline and scores it against the D3-10 asymmetric bar (ZERO unreviewed disposition false-skips; ≈90% placement), builds the confidence reliability curve that CALIBRATES the two D3-11 thresholds, and projects the full-corpus wall-clock from measured tokens/s against the NFR-7 336 h ceiling — plus the FR-C7 miner turning manual corrections into a capped, coverage-balanced, deterministic exemplar block and human-approvable candidate Tier-1 rules; all fully exercised against the MOCK provider, with the live 1k-object gate run DEFERRED (no local endpoint in this environment).**

## Performance
- **Duration:** ~50 min
- **Completed:** 2026-07-07
- **Tasks:** 2 (both TDD: RED test commit → GREEN feat commit)
- **Files created:** 6 (4 source, 2 test) · **Files modified:** 1

## Accomplishments
- **`classify/pilot.py` (Task 1):** `run_pilot` runs the labelled slice through `tier2.run_tier2` (inheriting its per-batch resumability + idempotency), measures the object count + per-object token cost via the FR-C8 estimator BEFORE the run (the remainder empties as rows land), and captures the provider's measured `tokens_per_sec`. `score_pilot` returns `disposition_false_skips` (unreviewed wrong skips — the gate count; a review-routed miss is excluded by construction), `placement_accuracy`, and a 10-bin confidence reliability curve. `calibrate_thresholds` derives the two D3-11 values — the strict skip threshold at the zero-false-skip level, the placement threshold at the ≈90% knee. `project_nfr7` reuses `estimate.project_wall_clock_hours` against the 336 h ceiling.
- **`commands/pilot.py` + `cli.py` (Task 1/2):** the `pilot` verb renders the D3-10 bars, the calibrated thresholds, and the NFR-7 projection (`--labelled <path.json>`, terminal table + `--json`); `--feedback` surfaces the FR-C7 miner (no new cli verb, per plan).
- **`feedback/miner.py` (Task 2):** `mine_corrections` is a read-only query over `classifications WHERE tier='manual'` joined to `files.kind`/parent-dirs. It builds a capped (≤8), coverage-balanced (round-robin across buckets), deterministic exemplar block for the prompt slot, and mines candidate Tier-1 rules (`kind:*` / `path:*` signals) — proposed ONLY when a signal maps to one bucket with ≥2 distinct backing objects. Proposals only; nothing is written to the catalog or `categories.toml`.

## Task Commits
1. **Task 1: 1k-object pilot harness + reliability curve + NFR-7 projection** — `9bf6a73` (test) → `012f1be` (feat)
2. **Task 2: FR-C7 correction miner (exemplars + candidate rules)** — `e84ec1b` (test) → `c0366f8` (feat)

## Files Created/Modified
- `src/diskarchiver/classify/pilot.py` — pilot harness: run/score/calibrate/project.
- `src/diskarchiver/commands/pilot.py` — `pilot` verb (pilot run + `--feedback`).
- `src/diskarchiver/feedback/__init__.py`, `feedback/miner.py` — FR-C7 miner.
- `src/diskarchiver/cli.py` — registered the `pilot` verb (`--labelled`, `--corpus-size`, `--feedback`, `--json`).
- `tests/integration/test_pilot_bars.py` — 11 tests (scoring, calibration, projection, end-to-end mock run, `--json`, `@slow` live gate that skips).
- `tests/unit/test_feedback_miner.py` — 5 tests (cap, determinism, prompt_version bump, candidate-rule proposals, read-only).

## Decisions Made
- **run_pilot uses the production path, not a parallel one:** it calls the real `tier2.run_tier2` and reads back the recorded verdicts, so the pilot measures exactly what a real run does (resumable, idempotent, keep-defaulting) rather than a re-implementation.
- **Pure scoring, injected gold:** `score_pilot`/`calibrate_thresholds` operate on `PilotResult` + a `labels` map, making the D3-10/D3-11 logic unit-testable without a catalog; `run_pilot` supplies the records from a live run.
- **No auto-write of mock-derived thresholds:** the pilot reports the calibrated thresholds but does NOT mutate `diskarchiver.toml` (a mock run would bake misleading numbers into the user's config). Applying calibrated thresholds to `[classify]` after a REAL pilot is a documented deferred user step.
- **FR-C7 miner is read-only + human-gated:** candidate rules are proposals; the user approves them into `categories.toml` by hand (§8.6.1, T-3-SC).

## Deviations from Plan
The plan's Task 1 action says to "write the calibrated thresholds back to config as pilot-derived values." I did **not** auto-write them.
- **Rationale:** there is no live LLM endpoint in this environment (deferred in 03-06), so a pilot here runs only against the deterministic MOCK. Writing mock-derived thresholds into the user's `diskarchiver.toml` would bake misleading, non-pilot numbers into config and silently supersede the conservative placeholder defaults with fiction. The threshold-application step is therefore surfaced in the command output and recorded as a deferred user step tied to the real pilot run (deferred-items.md, 03-07 step 4).
- **Impact:** none on the machinery — `calibrate_thresholds` produces and the command reports the two D3-11 values; only the config mutation (a one-line `[classify]` edit) is deferred to the human running the live gate. No scope change.

## Known Stubs
None. The pilot exercises the real `tier2.run_tier2` and `feedback/miner.py` runs a real read-only query; all values flow through the production path. Confidence thresholds and `placement_excerpt_kb` remain the conservative pilot-tunable `[classify]` defaults from 03-05 — explicitly not final, calibrated by the live pilot (D3-11/Q-8).

## Threat Model Compliance
- **T-3-04 (disposition data loss):** the pilot's pass condition is ZERO *unreviewed* disposition false-skips; `_is_false_skip` counts a wrong skip only when `needs_review` is False, so a review-routed miss can never be counted as a pass — the bar cannot be gamed. Tests `test_review_routed_disposition_miss_is_not_a_false_skip` + `test_calibrate_disposition_threshold_is_zero_false_skip_level` enforce this.
- **T-3-01 (mined exemplars):** exemplars are drawn from human-approved `tier='manual'` rows only and injected through the same fenced prompt slot; `test_injected_exemplars_change_prompt_version` proves the provenance bump.
- **T-3-SC (candidate rule promotion):** candidate rules are proposals only; `test_miner_writes_nothing_to_disk_or_config` asserts `categories.toml` mtime and the classifications row count are both unchanged after mining.

## Deferred Work (for the phase verifier)
- **The live 1k-object pilot run — the actual M2 gate artifact — is DEFERRED** (no local endpoint here). See `deferred-items.md` (03-07): after the runtime install, run `pilot --labelled <slice.json>` against a live model, review the D3-10 bars + calibrated D3-11 thresholds + NFR-7 projection, write the calibrated thresholds into `[classify]`, and run `pilot --feedback` to mine the review corrections. `test_pilot_against_real_endpoint_is_the_m2_gate_artifact` is the `@slow` placeholder (skips without an endpoint). NFR-7 remains NOT validated live — projection/code path only.

## Next Phase Readiness
- **Requirements marked complete this plan:** FR-C7 (feedback miner — exemplars + candidate rules).
- **NOT marked complete:** NFR-7 (projection code path exists; live compute-ceiling validation is the deferred pilot run); the M2 gate itself (the live 1k pilot review) is the end-of-phase human-check.
- **M3 (Gate-2 placement approval):** consumes the `stage='placement' tier='llm'` rows; the corrections it records become the miner's `tier='manual'` input, closing the FR-C7 loop.

## Self-Check: PASSED

All 6 created files present on disk; `cli.py` carries the `pilot` verb. Task commits verified in git history (RED test → GREEN feat for both tasks). Full non-slow suite green: **467 passed, 3 skipped, 7 deselected** (+16 over the 03-06 baseline of 452). Ruff clean across `src/diskarchiver/` and the new tests. `pilot --help` shows `--labelled`/`--feedback`/`--json`; the `@slow` live-gate IT skips cleanly (no endpoint).

---
*Phase: 03-classification-m2*
*Completed: 2026-07-07*
