---
phase: 02-disposition-ingest-dedup-m1
plan: 15
subsystem: testing
tags: [nfr-4, nfr-13, fr-s9, benchmark, sqlite, explain-query-plan, concurrency, m1-gate]

# Dependency graph
requires:
  - phase: 02-03
    provides: generate_scale_catalog (10M/4M) + generate_multi_drive corpora, cas_dest/mock fixtures
  - phase: 02-09
    provides: cas.store.hash_and_tee_temp / finalize_published_temp / stage_object
  - phase: 02-12
    provides: scan.capture.capture_drive fused pipeline + commands.capture (FR-S9 summary)
  - phase: 02-13
    provides: commands.ingest keep-set staging + teed-then-skipped auto-clean
  - phase: 02-14
    provides: dedup.reports + v_dupes/v_drive_novelty/v_object_locations + commands.dupes
provides:
  - NFR-4 scale gate (dupes <30s at 10M/4M + EXPLAIN QUERY PLAN index proof after ANALYZE)
  - NFR-13 multi-volume concurrency gate (≥3 pipelines ≤1.3× slowest, single-writer, no-stall)
  - SPEC §15 M1 gate e2e (10 drives, ≥3 concurrent, staged==keep, dup-factor report, preflight PASS/BLOCK)
  - FR-S9 per-scan summary assertion (committed-row-derived + timestamped FR-R4 event)
affects: [phase-close, M1-milestone-signoff, M2-classification]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "EXPLAIN QUERY PLAN index-use assertions keyed on index NAMES (robust to alias/plan changes)"
    - "N-pipeline-through-one-CatalogWriter helper via ThreadPoolExecutor with pre-fetched scan ids"
    - "benchmark-marked scale/timing tiers separated from unmarked correctness tiers"

key-files:
  created:
    - tests/integration/test_scale_bench.py
    - tests/integration/test_multivolume.py
    - tests/integration/test_m1_gate.py
  modified: []

key-decisions:
  - "v_unaccounted's outer SCAN f is the expected candidate-file enumeration; only the correlated NOT EXISTS branches must be index-driven (asserted by index name)"
  - "The synthetic scale generator produces within-drive (not cross-drive) duplicates because n_unique=4M is a multiple of n_drives=10; the NFR-4 gate is timing + query-plan, not corpus shape"
  - "M1 e2e drives capture_drive directly through one writer + compose_object_dispositions + real ingest command (rather than the resume-path capture command over the pre-seeded corpus) to actually exercise fused-tee → teed-then-skipped reclaim → staged==keep"
  - "Preflight in the e2e uses the real DestinationCapabilities/_FakePlatform contract (test_preflight_dest pattern), not the shape-incompatible mock_preflight_platform fixture"

patterns-established:
  - "Index-use proof re-asserted at TRUE 10M scale (plans depend on ANALYZE stats), not just at the 200k structural sample"
  - "Single-writer invariant encoded as an executable guard: db.connect call count must stay exactly 1"

requirements-completed: [NFR-4, NFR-13, FR-S9]

# Metrics
duration: ~90min
completed: 2026-07-07
---

# Phase 2 Plan 15: Scale + Concurrency + M1-Gate Validation Harness Summary

**Three benchmark-marked integration gates prove the M1 milestone's quantitative thresholds against the full-scale corpora — `dupes` <30 s at 10M rows/4M objects with every query-plan branch index-driven after ANALYZE, ≥3 concurrent capture pipelines scaling ≤1.3× the slowest drive through the single CatalogWriter, and the SPEC §15 10-drive e2e (staged==keep, dup-factor report, preflight PASS/BLOCK) — plus an FR-S9 per-scan-summary assertion.**

## Performance

- **Duration:** ~90 min
- **Tasks:** 3 / 3
- **Files created:** 3 (test-only; no production code — this is the phase validation harness)

## Accomplishments

### Task 1 — NFR-4 scale gate (`tests/integration/test_scale_bench.py`)
- Module fully `benchmark`-marked (`pytestmark`) so a default `-m "not benchmark"` run never pays the 10M cost.
- `test_indexed_hash_lookup_under_1ms`: point hash lookup served by the COVERING `idx_files_hash(hash, drive_id, size)`.
- `test_dupes_query_plans_use_indexes`: every `dupes`/novelty report query streams off `idx_files_hash`; every `v_unaccounted` NOT EXISTS branch resolves by its declared index (`idx_scans_drive_status`, `idx_plan_items_hash`, `idx_plan_items_tree`, `idx_classifications_lookup`) after `ANALYZE`. The `path GLOB` exclusions branch is run with and without anchored-prefix rows and asserted as the single permitted `SCAN e` (documented, index-hostile) — the outer `SCAN f` candidate enumeration is documented as the expected driving scan, not a NOT-EXISTS branch.
- `test_dupes_under_30s_at_10m_rows`: builds the synthetic 10M-row/4M-object catalog via `generate_scale_catalog(analyze=True)`, times the full `dupes` report path, asserts <30 s, and re-asserts index use at TRUE 10M scale. **Ran green:** dupes path <30 s (whole test 74 s incl. bulk load + ANALYZE). Load guarded by a 900 s ceiling so a load regression fails loudly.

### Task 2 — NFR-13 multi-volume concurrency gate (`tests/integration/test_multivolume.py`)
- `test_three_pipeline_scaling_under_1_3x` (`benchmark`): ≥3 `capture_drive` pipelines through ONE `CatalogWriter`; measured ratio ≈0.96 (bound 1.30).
- `test_slow_or_bad_drive_does_not_stall_others` (unmarked): an error-storm `hash_fn` on one drive trips its own `HealthMonitor` (halts after 5 consecutive errors) while the other two complete all 16 rows.
- `test_single_writer_holds_under_concurrency` (unmarked): `db.connect` counted — exactly one write connection serves all pipelines; a per-drive-connection regression (SQLITE_BUSY storm) would fail.

### Task 3 — SPEC §15 M1 gate e2e + FR-S9 (`tests/integration/test_m1_gate.py`)
- `test_capture_emits_per_scan_summary` (unmarked): the real `capture` command's FR-S9 summary carries files/bytes/errors/novelty%/throughput, cross-checked against committed `scans` tallies + `v_drive_novelty`, with a timestamped FR-R4 `capture` event.
- `test_m1_gate_end_to_end` (`benchmark`): 10-drive corpus; `preflight-dest` PASS on a capable destination and hard-block on the FATAL-EXDEV variant; ≥3 concurrent fused captures (peak concurrency asserted); disposition composed; `ingest` advances every drive to `ingested`; `staged == keep set` (30==30 at n=3 during dev; no skip staged, teed-then-skipped reclaimed) read from committed `objects.state`; `dupes` reports count/byte factor >1 with per-drive factors and novelty.

## Benchmark results (this environment)
- **NFR-4:** dupes report path <30 s at 10M/4M (gate passed; full test 74 s incl. bulk load + ANALYZE).
- **NFR-13:** 3-pipeline concurrent ≈0.96× the slowest solo drive (bound 1.30×).
- **M1 e2e:** all 5 SPEC §15 clauses green on the fixture corpus.

## Deviations from Plan

### [Rule 3 — Blocking-fit] Preflight in the M1 e2e uses DestinationCapabilities, not `mock_preflight_platform`
- **Found during:** Task 3.
- **Issue:** The plan named `mock_preflight_platform`, but that fixture's report namespace (`cross_dir_atomic_rename`, `create_rename_delete`, `fatal_capable`, …) is shape-incompatible with the real `commands.preflight_dest.run`, which calls `platform.probe_destination()` → `DestinationCapabilities` (`same_filesystem`, `basic_rw`, `free_bytes`, …) and `dataclasses.asdict(caps)`.
- **Fix:** Followed the working `tests/integration/test_preflight_dest.py` pattern — build `DestinationCapabilities` + a `_FakePreflightPlatform`, monkeypatch `preflight_dest.resolve_platform`. This exercises the real preflight verdict (PASS + FATAL-EXDEV block) rather than a fixture that the command cannot consume.
- **Commit:** 4171b83.

### [Rule 3 — Blocking-fit] M1 e2e drives `capture_drive` + compose + `ingest` directly, not the `capture` command over the pre-seeded corpus
- **Found during:** Task 3.
- **Issue:** `generate_multi_drive` pre-seeds `files` rows against a `running` scan; `commands.capture.run` would treat that as a RESUME (all paths in `skip_paths`) and stage nothing, defeating the staged==keep assertion.
- **Fix:** The e2e runs the concurrent fused `capture_drive` (single-writer helper) → `disposition_rules.compose_object_dispositions` → the real `ingest` command, which genuinely exercises the fused-tee → teed-then-skipped auto-clean → keep-only staging path. The `capture` command's own FR-S9 summary is covered separately (fresh-tree drive) in `test_capture_emits_per_scan_summary`.
- **Commit:** 4171b83.

### [Correctness] v_unaccounted assertion scope + scale-generator dup shape
- The outer `SCAN f` in `v_unaccounted` is the expected candidate-file enumeration (FR-V3), not a NOT-EXISTS branch; the index-use assertions target the correlated subqueries only.
- The synthetic scale generator yields within-drive (not cross-drive) duplicates (n_unique=4M is a multiple of n_drives=10), so cross-drive `v_dupes` is legitimately empty at 10M — the NFR-4 assertions target the overall factor (2.5×), row counts, timing, and query plans, not cross-drive group shape.
- **Commit:** 821d754.

## Authentication Gates
None.

## Known Stubs
None. All three modules are executable gates asserting against the real production modules and full-scale corpora.

## Human Checks (end-of-phase, physical hardware only)
- **NFR-4 on real hardware:** run `test_dupes_under_30s_at_10m_rows` on the actual workstation — confirm dupes <30 s (memory/disk-heavy 10M/4M ANALYZE'd load is hardware-dependent). *Ran green in this environment (dupes <30 s).* 
- **NFR-13 true throughput:** attach ≥3 physical source drives, run concurrent `capture`, confirm total ≤1.3× the slowest drive's solo run and that stalling/unplugging one drive does not stall the others (injected `hash_fn` delays cannot substitute for real media throughput).
- **SPEC §15 preflight on the real mount:** run `preflight-dest` against the user's real external APFS runtime volume; confirm PASS (cross-dir atomic rename between `staging/`/`INGEST/`/`archive/`, create/rename/delete, free-space).
- **Real M1 campaign:** confirm a real ≥10-drive campaign scans+classifies+stages with a coherent duplicate-factor report on the runtime destination.

## Verification
- Primary gate (green): `uv run pytest -q -m "not benchmark" tests/integration/test_multivolume.py tests/integration/test_m1_gate.py::test_capture_emits_per_scan_summary` → 3 passed.
- Structural NFR-4 sample (green): `-m benchmark test_scale_bench.py::test_dupes_query_plans_use_indexes ::test_indexed_hash_lookup_under_1ms` → 2 passed.
- Full benchmark suite (green): all 5 benchmark gates → 5 passed in ~79 s.
- Regression: full non-benchmark suite → 345 passed, 0 failed.
- `uv run ruff check` on all three files → clean.

## Self-Check: PASSED
- Files exist: test_scale_bench.py, test_multivolume.py, test_m1_gate.py — all present.
- Commits exist: 821d754, 6623b79, 4171b83 — all in `git log`.
