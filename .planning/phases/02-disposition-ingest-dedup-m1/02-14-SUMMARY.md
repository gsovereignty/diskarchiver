---
phase: 02-disposition-ingest-dedup-m1
plan: 14
subsystem: dedup-reporting
tags: [sqlite, dedup, novelty, read-only-wal, cli, fr-q1, fr-q2, fr-q3]

# Dependency graph
requires:
  - phase: 02-01
    provides: "§10 views v_object_locations / v_dupes / v_drive_novelty + idx_files_hash (migration 002)"
  - phase: 02-03
    provides: "synthetic multi-drive corpus fixture (tests/fixtures/multi_drive.py, multi_drive_catalog)"
provides:
  - "dedup.reports: pure read-only SQL report functions (dup factor, novelty, location sets, drift)"
  - "dupes verb: overall + per-drive duplicate factor, largest groups, per-drive novelty (table + --json)"
  - "report verb: object location sets (FR-Q1) + same-content/same-name drift (FR-Q3) (table + --json)"
affects: [02-15-dedup-latency-gate, retirement-gate, carousel-scan-next-decision]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Pure injected-connection SQL service (status._FLEET_QUERY discipline applied to dedup)"
    - "Read-only WAL report reads via db.connect_readonly (never blocks the single writer)"
    - "SQL-derived basename via REPLACE(path, RTRIM(path, REPLACE(path,'/','')), '') idiom"

key-files:
  created:
    - src/diskarchiver/dedup/__init__.py
    - src/diskarchiver/dedup/reports.py
    - tests/integration/test_dedup.py
    - tests/unit/test_dedup_reports.py
  modified:
    - src/diskarchiver/commands/dupes.py
    - src/diskarchiver/commands/report.py
    - tests/unit/test_cli_verbs.py

key-decisions:
  - "copies = COUNT(DISTINCT drive_id) (cross-drive sightings); wasted_bytes = size*(copies-1)"
  - "Content hashes returned hex-encoded for JSON safety; object_locations hash filter takes raw digest bytes"
  - "report kinds validated against a fixed allow-list (objects|locations|same-content|same-name); unknown -> ClickException (T-02-14-04)"
  - "Duplicate-factor computed both by count and by bytes; per-drive metric = fraction of a drive's distinct-object bytes also present elsewhere"

patterns-established:
  - "Injected read-only connection dedup service: reports.py opens nothing, writes nothing, queries only the §10 views"
  - "Verb = presentation only; all SQL delegated to dedup.reports (dupes/report own table+json rendering)"

requirements-completed: [FR-Q1, FR-Q2, FR-Q3]

# Metrics
duration: ~25min
completed: 2026-07-07
---

# Phase 2 Plan 14: Cross-Drive Dedup + Novelty Reports Summary

**Fixture-proven cross-drive duplicate-factor and per-drive novelty reporting over the §10 WAL views — `dedup.reports` pure SQL functions consumed by the `dupes` and `report` verbs, rendering aligned tables or `--json`, all reads through a read-only connection that can never mutate the catalog or block the single writer.**

## Performance

- **Duration:** ~25 min
- **Completed:** 2026-07-07
- **Tasks:** 2/2
- **Files modified:** 7 (4 created, 3 modified)

## Accomplishments
- `dedup/reports.py`: seven pure, read-only report functions over `v_object_locations` / `v_dupes` / `v_drive_novelty` — overall + per-drive duplicate factor (count AND byte), largest duplicate groups with wasted-byte estimate, per-drive novelty (the G2 carousel / pure-copy signal), object location sets (FR-Q1), and same-content-different-name / same-name-different-content drift (FR-Q3).
- `dupes` and `report` verbs: presentation-only, open a read-only WAL connection (`db.connect_readonly`), delegate all SQL to `dedup.reports`, and emit a plain aligned terminal table by default or a valid `--json` payload (D2-17 / M0 ethos).
- Correctness proven on a hand-computed known 3-drive profile: the pure-copy drive shows exactly zero novelty (protecting the G1 retirement decision), the largest group ranks the object on all three drives first, and both FR-Q3 drift views resolve to their exact known membership. Cross-checked against the shared 02-03 synthetic corpus.

## Task Commits

1. **Task 1 (RED): failing dedup report correctness suite** - `9a4111f` (test)
2. **Task 1 (GREEN): implement dedup.reports read-only SQL functions** - `9c43e12` (feat)
3. **Task 2 (RED): failing dupes + report verb tests** - `6e5b1e8` (test)
4. **Task 2 (GREEN): implement dupes + report verbs** - `b5d6039` (feat)

_TDD: each task committed RED (test) then GREEN (feat)._

## Files Created/Modified
- `src/diskarchiver/dedup/__init__.py` - dedup package marker.
- `src/diskarchiver/dedup/reports.py` - pure read-only SQL report functions (FR-Q1/Q2/Q3) over the §10 views; hashes hex-encoded, parameterized binds, SQL-derived basename.
- `src/diskarchiver/commands/dupes.py` - `dupes` verb: overall/per-drive dup factor, largest groups, per-drive novelty; table + `--json`.
- `src/diskarchiver/commands/report.py` - `report <kind>` verb: FR-Q1 location sets + FR-Q3 drift; fixed kind allow-list; table + `--json`.
- `tests/integration/test_dedup.py` - correctness suite over a known inline 3-drive profile + shared 02-03 corpus cross-check.
- `tests/unit/test_dedup_reports.py` - verb table/`--json` output, unknown-kind rejection, and read-only non-contention under an open writer transaction.
- `tests/unit/test_cli_verbs.py` - removed `dupes`/`report` from the not-yet-implemented parametrize (they are now implemented), matching the 02-08/02-11 stub-fill precedent.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] `test_cli_verbs.py` not-implemented assertions obsoleted by the stub fill**
- **Found during:** Task 2 (post-implementation full-suite check)
- **Issue:** `tests/unit/test_cli_verbs.py` parametrized `["dupes"]` and `["report"]` as still-stubbed verbs asserting "not yet implemented" in output. Filling the `run()` bodies makes `dupes` render an (empty) table and `report` reject the missing kind — both no longer print the stub message.
- **Fix:** Removed the `dupes`/`report` entries from the `test_each_stub_resolves_and_reports_not_implemented` parametrize and added an explanatory `NOTE (02-14)`, exactly as plans 02-08 (preflight-dest) and 02-11 (snapshot) did for their own stub fills.
- **Files modified:** `tests/unit/test_cli_verbs.py`
- **Note:** This shared test file was concurrently edited by plan 02-10 (approve/reject stub fill). Both edits merged cleanly; the committed file passes (5 passed) with both the 02-14 and 02-10 NOTEs present.

## Known Follow-ups (human check)

- **`report` CLI `kind` wiring:** the 02-02 `cli.py` `report` delegator passes only `(config, json_output)` and no `kind`, so `diskarchiver report <kind>` cannot yet select a kind from the command line (an unbound `report` invocation raises a clean `ClickException`). Wiring a `kind` argument into the `cli.py` delegator is a follow-up owned by whoever owns `cli.py` (02-02). Per the 02-14 PLAN action, this plan does NOT modify `cli.py`. The `report.run(config, kind, json_output)` surface (the FR-Q1/Q3 contract) is fully implemented and exercised by `tests/unit/test_dedup_reports.py`. `dupes` is fully CLI-wired. This mirrors the documented 02-08 `preflight-dest` `dest`-wiring follow-up.

## Verification
- `uv run pytest tests/integration/test_dedup.py tests/unit/test_dedup_reports.py -x -q` → 18 passed.
- `uv run pytest ... test_cli_verbs.py test_fixtures_smoke.py test_migration_002_m1.py` → 34 passed (gate + dependency suites).
- `uv run ruff check` on all created/modified source + test files → clean.
- Acceptance greps: `connect_readonly` present in both verbs; no `INSERT/UPDATE/DELETE/writer.submit` in either verb; `v_(dupes|drive_novelty|object_locations)` present in reports.py; no write-connection call in reports.py.

## Self-Check: PASSED
