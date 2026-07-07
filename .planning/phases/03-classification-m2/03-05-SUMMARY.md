---
phase: 03-classification-m2
plan: 05
subsystem: classification
tags: [tier2, llm, fr-c3, fr-c4, fr-c5, fr-c9, d3-04, q-18, q-20, cas-excerpt, resumable, idempotent]

# Dependency graph
requires:
  - phase: 03-classification-m2
    plan: 03
    provides: "classify --tier1 + coverage harness; commands/classify.py verb (one verb, many modes); m1_catalog fixture; NINE_BUCKETS + place() closed-vocab guard; second_level_folders taxonomy parse"
  - phase: 03-classification-m2
    plan: 04
    provides: "llm/ provider layer — Provider protocol + get_provider (local-only); render_prompt + prompt_version; run_batch/run_ladder retry ladder; tier2_source + SUPERSEDE_ON_PROMPT_CHANGE_SQL; DISPOSITION/PLACEMENT schema + validate; MockProvider"
  - phase: 02-disposition-ingest-dedup-m1
    provides: "disposition/rules.KEEP_DOMINANCE_SQL + skip()/reason_precedence; classifications ON CONFLICT audit shape; CatalogWriter; events.emit; cas/store.cas_object_path; approve.py per-unit atomic-commit resumability pattern"
provides:
  - "llm/batch.py — select_remainder (D3-04-filtered placement set), select_ambiguous_trees (FR-C9 M1-deferred default-keep trees), pack_batches (Q-18 token budget + per-stage sizing + resume key)"
  - "classify/tree_verdict.py — classify_ambiguous_trees (metadata-only FR-C9 disposition, keep-default) + propagate (Q-20 keep-dominance, reuses rules.KEEP_DOMINANCE_SQL)"
  - "classify/excerpt.py — read_excerpt (FR-C3 first-N-KB read via cas_object_path, CAS-only, pilot-tunable placement_excerpt_kb)"
  - "classify/tier2.py — run_tier2 full two-stage pass (disposition + placement), input_digest over the rendered input, per-batch commit (resumable), idempotent upsert, D3-13 needs_review routing"
  - "commands/classify.py + cli.py — classify --tier2 <slug> mode (config-selected provider, catalog-wide, run-level audit event)"
affects: [03-06-estimator-real-adapters, 03-07-pilot, gate2-placement-m3, tier2-writer]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "D3-04 upstream filter expressed as the SAME predicate rules.KEEP_DOMINANCE_SQL uses (sensitive + TM-only exclusion) — defence-in-depth so the two forced-override populations can never enter the LLM's decision space"
    - "Tier-2 verdict propagation REUSES rules.KEEP_DOMINANCE_SQL (stage sighting verdicts in a TEMP table, compose in SQL with the sensitive/TM absolute overrides) — no reimplemented keep-dominance algorithm (Pattern 5/Q-20)"
    - "input_digest = BLAKE3 of exactly the rendered model input (placement includes the CAS excerpt); ON CONFLICT(hash,stage,tier,source) upsert + resume-skip of current-source rows = idempotent + resumable-from-last-committed-batch"
    - "needs_review is a DERIVED/encoded property (no schema change): placement needs_review = dest_suggestion at the top-level bucket only (no second level, D3-13); a below-threshold disposition-skip = keep-default (never a silent skip)"
    - "single-threaded Tier-2 orchestration writes directly on the one catalog connection with per-batch events.emit + commit (approve.py atomic-per-unit pattern) for true per-batch resumability"

key-files:
  created:
    - src/diskarchiver/llm/batch.py
    - src/diskarchiver/classify/tree_verdict.py
    - src/diskarchiver/classify/excerpt.py
    - src/diskarchiver/classify/tier2.py
    - tests/unit/test_upstream_override_filter.py
    - tests/unit/test_ambiguous_tree_selection.py
    - tests/unit/test_tree_verdict_propagation.py
    - tests/unit/test_excerpt.py
    - tests/unit/test_classification_idempotency.py
  modified:
    - src/diskarchiver/commands/classify.py
    - src/diskarchiver/cli.py

key-decisions:
  - "A tree is not a content object, so its Tier-2 disposition verdict row is keyed by tree_instances.tree_hash; an objects row for that hash is backfilled first so the classifications.hash→objects(hash) FK holds (mirrors rules.compose_object_dispositions). Such a row is inert — no files sighting references a tree_hash, so it never appears in v_unaccounted/dedup/v_object_locations."
  - "Tier-2 writes go directly on the single catalog connection with a per-batch events.emit + conn.commit() (the approve.py atomic-per-unit pattern the plan cites for resumability), NOT the async CatalogWriter queue: a concurrent async writer committing the same connection would race the per-batch commits, defeating true per-batch resumability. The 'single CatalogWriter' intent (one writer, one connection, parameterized module-constant SQL) is fully preserved — Tier-2 is single-threaded, so this thread IS the sole writer."
  - "needs_review is stored within existing columns (no schema migration, R-OQ2): placement below-threshold/model-flagged/no-second-level → dest_suggestion recorded at the top-level bucket only (the D3-13 signal the coverage fit-report already detects); disposition below-threshold/hedged skip → keep-default with the low confidence recorded. Functions also return explicit needs_review flags for callers."
  - "Tier-2 placement fit test is 'has a second-level suggestion + clears the (looser) threshold + not model-flagged'; the finer enumerated-second-level check stays the D3-12 coverage report / M3 review concern, keeping tier2 decoupled from the taxonomy parser."
  - "select_remainder excludes only Tier-1 (tier='rule') placement rows so the ON CONFLICT upsert governs Tier-2 re-runs; run_tier2 additionally skips items already carrying a current-source (model+prompt_version) llm row, giving resume-from-first-incomplete-batch without rewriting committed rows."

patterns-established:
  - "Two Tier-2 stages on one verb: classify --tier2 runs disposition (metadata-only trees) then placement (CAS excerpt), extending commands/classify.py — no new cli verb (as 03-03 anticipated)"
  - "Metadata-only disposition items carry NO excerpt key (DD-2); render_prompt only appends an excerpt for stage='placement', so the DD-2 boundary is structural"

requirements-completed: [FR-C3, FR-C4, FR-C5, FR-C9, FR-C10]

# Metrics
duration: ~55min
completed: 2026-07-07
---

# Phase 3 Plan 05: Tier-2 orchestration — ambiguous-tree disposition + placement remainder Summary

**Wired the full local-only Tier-2 pass behind `classify <slug> --tier2`: a D3-04 upstream filter and Q-18 token-budget packer feed the provider, the M1-deferred ambiguous trees are dispositioned metadata-only (FR-C9) and propagate to member objects by reused keep-dominance (Q-20), and the kept remainder is placed using a bounded first-N-KB CAS excerpt (FR-C3) — every row schema-validated, auditable (`input_digest`), idempotent, resumable per batch, keep-defaulting, and with sensitive/TM data provably kept out of the model's reach.**

## Performance
- **Duration:** ~55 min
- **Completed:** 2026-07-07
- **Tasks:** 3 (all TDD: RED test commit → GREEN feat commit)
- **Files created:** 9 (4 source, 5 test) · **Files modified:** 2

## Accomplishments
- **`llm/batch.py` (Task 1):** `select_remainder` yields the placement input set — keep objects lacking a Tier-1 placement row, with `objects.sensitive=1` and Time-Machine-only members filtered out UPSTREAM using the same predicate `rules.KEEP_DOMINANCE_SQL` uses (D3-04 defence-in-depth). `select_ambiguous_trees` yields the M1-deferred default-keep trees (excludes `backup:time-machine`, all-sensitive, and already-Tier-1-skipped trees). `pack_batches` honours `fixed + Σinput + reserved ≤ ctx×0.8` with per-stage sizing (disposition metadata-only larger; placement excerpt-bearing smaller) and a stable content-derived resume key; refuses to pack an un-probed context window.
- **`classify/tree_verdict.py` (Task 2):** `classify_ambiguous_trees` builds a metadata-only tree item (NO excerpt, DD-2), runs it through the retry ladder, and records ONE `stage='disposition' tier='llm'` row per tree (keyed by `tree_hash`, objects backfilled for the FK). The FR-C4 keep-default is hard-coded: a skip below the strict threshold — or any hedged/malformed/low-confidence verdict — is recorded `keep` + needs_review, never a silent tree-skip. `propagate` derives per-object dispositions by REUSING `rules.KEEP_DOMINANCE_SQL` (stage sighting verdicts in a TEMP table; compose in SQL with the sensitive/TM absolute overrides).
- **`classify/excerpt.py` (Task 3):** `read_excerpt` reads the first N KB (config `placement_excerpt_kb`, pilot-tunable Q-8) via `cas_object_path` — CAS only, never a source drive, never more than N KB; a monkeypatched-`open` spy proves the sole path opened is the CAS object.
- **`classify/tier2.py` + `commands/classify.py` + `cli.py` (Task 3):** `run_tier2` runs disposition then placement; each placement item gets its CAS excerpt attached BEFORE packing/rendering so it is part of the model input AND counted by the FR-C8 token estimate. `input_digest` = BLAKE3 of exactly the rendered input; per-batch `events.emit` + `commit` make the pass resumable (NFR-2); the `ON CONFLICT` upsert + current-source resume-skip make it idempotent. `dest_path_suggestion` is recorded as a suggestion string only (sanitization/collision is M3). `classify --tier2 <slug>` selects the provider by config (`get_provider`, local-only guard) and runs catalog-wide.

## Task Commits
1. **Task 1: D3-04 filter + ambiguous-tree selection + Q-18 packer** — `4218d6c` (test) → `980ece2` (feat)
2. **Task 2: FR-C9 tree disposition + Q-20 keep-dominance propagation** — `efc6076` (test) → `e31ee13` (feat)
3. **Task 3: FR-C3 CAS excerpt + Tier-2 placement run + `classify --tier2`** — `ccd9b40` (test) → `d781259` (feat)

## Files Created/Modified
- `src/diskarchiver/llm/batch.py` — Tier-2 input selection + Q-18 batch packer.
- `src/diskarchiver/classify/tree_verdict.py` — FR-C9 metadata-only tree disposition + Q-20 propagation.
- `src/diskarchiver/classify/excerpt.py` — FR-C3 bounded CAS excerpt read.
- `src/diskarchiver/classify/tier2.py` — full two-stage Tier-2 orchestration.
- `src/diskarchiver/commands/classify.py` — `--tier2` mode on the single `classify` verb.
- `src/diskarchiver/cli.py` — `--tier2` option wiring.
- `tests/unit/test_upstream_override_filter.py`, `test_ambiguous_tree_selection.py`, `test_tree_verdict_propagation.py`, `test_excerpt.py`, `test_classification_idempotency.py` — 19 new tests.

## Decisions Made
- **Tree verdict keying + objects backfill:** tree verdicts are keyed by `tree_instances.tree_hash`; an inert `objects` row is backfilled so the `classifications` FK holds (mirrors `compose_object_dispositions`). No `files` sight a tree_hash, so it never surfaces in `v_unaccounted`/dedup.
- **Direct-connection per-batch commits (not the async CatalogWriter):** true per-batch resumability requires atomic per-unit commits on ONE connection (the `approve.py` pattern the plan cites). A concurrent async writer committing the same connection would race those commits. Single-threaded Tier-2 = this thread is the sole writer; single-writer discipline, one connection, and parameterized module-constant SQL are all preserved.
- **needs_review encoding without a schema change (R-OQ2):** placement needs_review = `dest_suggestion` at the top-level bucket only (the same "no enumerated second level" signal `coverage.taxonomy_fit_report` already flags); disposition needs_review = keep-default with the low confidence recorded. Functions also return explicit `needs_review` flags.
- **Placement fit = second-level suggestion + threshold + not model-flagged**, leaving the enumerated-second-level taxonomy check to the D3-12 coverage report / M3 review (keeps tier2 decoupled from the taxonomy parser).

## Deviations from Plan
Plan executed as written, with two documented design reconciliations (both within Rule 3 — blocking design decisions needed to make the plan buildable against the real schema, no scope change):

**1. [Rule 3] Direct-connection per-batch commits instead of the async CatalogWriter for the mutating writes.**
- **Found during:** Task 2/Task 3 (writing the resumable per-batch path).
- **Issue:** The plan's signatures mention a `writer`/"single CatalogWriter" AND cite `approve.py`'s per-unit atomic commit for resumability. The async `CatalogWriter` commits on its own thread on its own cadence; combining it with the per-batch `conn.commit()` the resumability requirement demands would race two committers on one connection.
- **Fix:** Tier-2 writes directly on the single connection with per-batch `events.emit` + `conn.commit()` (the exact `approve.py` pattern). Tier-2 is single-threaded, so this is still one writer, one connection, parameterized module-constant upserts modelled on `rules._CLASSIFICATION_UPSERT_SQL`.
- **Files:** `tree_verdict.py`, `tier2.py`.

**2. [Rule 3] Tree verdict rows keyed by `tree_hash` with an inert `objects` backfill.**
- **Found during:** Task 2 (recording "one disposition row per tree" against a FK'd table).
- **Issue:** `classifications.hash` FK-references `objects(hash)` (foreign_keys=ON), but a tree is not a content object and has no `objects` row.
- **Fix:** Backfill an inert `objects` row for the `tree_hash` before the verdict upsert (mirrors `compose_object_dispositions`'s objects backfill). Documented as a known consideration below.

## Known Stubs
None. `read_excerpt` reads live CAS bytes; `run_tier2` writes real schema-validated rows through the mock provider (no real model needed — the real MLX/Ollama adapters + the FR-C8 estimator land in 03-06 behind a `checkpoint:human-verify`). Thresholds (`disposition_skip_min_confidence` 0.90, `placement_min_confidence` 0.70) and `placement_excerpt_kb` (4) are conservative **pilot-tunable** defaults, explicitly not final (calibrated in the 03-07 pilot, D3-11/Q-8).

## Threat Model Compliance
- **T-3-04 (disposition data loss):** D3-04 upstream filter (sensitive/TM never selected), metadata-only tree classification, keep-dominance propagation reusing `KEEP_DOMINANCE_SQL` with the two absolute overrides, and a hard keep-default below the strict threshold. Tests enumerate every keep-dominance case (all-under-skip→skip; any-outside/sensitive/TM→keep) and prove a below-threshold skip is kept.
- **T-3-03 (excerpt source read):** `read_excerpt` reads ONLY `cas_object_path`; the monkeypatched-`open` spy asserts the sole opened path is the CAS object and the read is bounded to N KB.
- **T-3-06 (model output → rows):** every verdict passes the retry ladder's `validate()` before upsert; a persistently-malformed disposition → keep+needs_review, a malformed placement stays unplaced in the reviewable remainder — never a garbage row.
- **T-3-07 (dest_path_suggestion):** recorded as a suggestion string only, never resolved to a filesystem path in M2.
- **T-3-05 (classifications writes):** parameterized module-constant upserts (`_DISPOSITION_LLM_UPSERT_SQL`, `_PLACEMENT_LLM_UPSERT_SQL`) modelled on `rules._CLASSIFICATION_UPSERT_SQL`; hashes/digests bound, never interpolated.

## Considerations for Later Plans
- **tree_hash objects rows and coverage:** a tree's `keep`/`skip:*` verdict row is keyed by `tree_hash` and its inert `objects` row would be counted by `coverage._TOTAL_KEEP_SQL` if `classify --coverage` were run AFTER a Tier-2 pass (coverage otherwise reads only `tier='rule'` placements). In practice coverage is the pre-Tier-2 gate, so this does not affect the M2 flow; a future coverage refinement could exclude tree_hash rows (e.g. `NOT IN (SELECT tree_hash FROM tree_instances)`) if the report is ever run post-Tier-2.

## Next Phase Readiness
- **03-06** implements the real OpenAI-compat (MLX) + native Ollama adapters + the FR-C8 estimator/hard caps behind the already-lazy `get_provider` factory; `run_tier2` is provider-agnostic and unchanged — swapping `provider='mock'` for a real local runtime is a config change.
- **03-07** (pilot) calibrates the two thresholds and `placement_excerpt_kb` against real data and validates the NFR-7 projection; all three are already config-driven pilot-tunable defaults.
- **Gate-2 placement approval (M3)** consumes the `stage='placement' tier='llm' status='proposed'` rows this plan writes; `dest_suggestion` is the model's suggestion string awaiting sanitization/collision resolution.

## Self-Check: PASSED

All 9 created files present on disk; both modified files carry the `--tier2` wiring. All 6 task commits (`4218d6c`, `980ece2`, `efc6076`, `e31ee13`, `ccd9b40`, `d781259`) exist in git history. Full non-slow suite green: **441 passed, 3 skipped, 5 deselected** (+19 over the 03-04 baseline). Ruff clean across `src/diskarchiver/` and the new tests. `classify --help` shows `--tier2`.

---
*Phase: 03-classification-m2*
*Completed: 2026-07-07*
