---
phase: 03-classification-m2
plan: 03
subsystem: classification
tags: [tier1, coverage, taxonomy, d3-12, d3-13, cli, click, sqlite, report]

# Dependency graph
requires:
  - phase: 03-classification-m2
    plan: 02
    provides: "classify/placement_rules.place_objects_tier1 (FR-C2 Tier-1 engine, stage='placement' tier='rule'); m1_catalog fixture; NINE_BUCKETS closed-vocab guard"
  - phase: 02-disposition-ingest-dedup-m1
    provides: "classifications table (disposition rows), CatalogWriter single-writer, events.emit dual-write, dupes.py read-only report + _table idiom, open_catalog/ClickException contract"
  - phase: 01-walking-skeleton
    provides: "cli.py flat-verb registration (_echo(impl.run(...))), db.connect_readonly WAL reader, config.load_rule_pack"
provides:
  - "classify/coverage.py — FR-C2 tier1_coverage (placed/keep ≥80% bar + per-bucket volume) and D3-12 taxonomy_fit_report (needs-review sample, never invents a folder); second-level folders PARSED from config/taxonomy.md"
  - "commands/classify.py — the single `classify` verb: `<slug> --tier1` placement run + `--coverage` report (table/--json)"
  - "cli.py `classify` verb registration"
  - "config/taxonomy.md v1 finalization (D3-12) — nine top-level buckets frozen, second-level retained pending real corpus; prompt_version coupling recorded"
affects: [tier2-llm, pilot, tree_verdict, gate2-placement-m3, feedback-loop]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "coverage.py follows dedup/reports.py: read-only, catalog-only, module-level named SQL, plain-dict returns for the command layer to render"
    - "taxonomy second-level folders parsed from the shipped config/taxonomy.md fenced tree (brace + indented forms), never hard-coded in Python — the taxonomy stays user-governed (D3-12)"
    - "classify verb = one verb, many modes (--tier1 mutating / --coverage read-only); later plans extend commands/classify.py with --tier2/--pilot/--vision, no new cli verbs"

key-files:
  created:
    - src/diskarchiver/classify/coverage.py
    - src/diskarchiver/commands/classify.py
    - tests/integration/test_tier1_coverage.py
    - tests/unit/test_classify_command.py
  modified:
    - src/diskarchiver/cli.py
    - config/taxonomy.md
    - config/categories.toml

key-decisions:
  - "Coverage denominator = unique KEEP objects (disposition keep verdict, no skip:* row); numerator = those also carrying a stage='placement' tier='rule' row. coverage_pct is a percentage (placed/total*100); 0.0 on an empty keep set. On the fixture: 2/4 = 50% (BELOW the synthetic bar, as expected — the real ≥80% check is end-of-phase)."
  - "A placement is 'poorly-fitting' (D3-13 → needs_review) when it sits at a top-level bucket with no enumerated second-level folder assigned; the fit report echoes the engine's category verbatim and NEVER proposes/invents a second level."
  - "--tier1 <slug> runs the catalog-wide (per-unique-object) engine — placement is inherently per dedup'd object, not per drive; the slug validates the bound drive (ClickException on unknown) and scopes the human-facing summary (placed vs Tier-2 remainder)."
  - "D3-12 finalization run against the m1_catalog fixture because the real M1 catalog is empty at freeze time; second-level folders and Q-9 date bounds RETAINED (no data warrants changes), ≥80% confirmation left open for end-of-phase human-check."

patterns-established:
  - "config-parsed taxonomy fit: the ≥80% coverage bar and the taxonomy sanity-check are computable from the catalog + shipped taxonomy config, and inspectable via `classify --coverage [--json]`"

requirements-completed: [FR-C1, FR-C2]

# Metrics
duration: ~35min
completed: 2026-07-07
---

# Phase 3 Plan 03: Tier-1 coverage harness + `classify` verb + D3-12 taxonomy finalization Summary

**Wired the Tier-1 placement engine into a runnable `classify <slug> --tier1` verb and a read-only `classify --coverage` report that states the FR-C2 ≥80% coverage figure and a D3-12 taxonomy-fit report (per-bucket volume + a needs-review sample of top-level-only placements, with second-level folders parsed from `config/taxonomy.md`, never invented), then froze taxonomy v1 — nine top-level buckets untouched, second level sanity-checked against the fixture with the real-corpus ≥80% check deferred to end-of-phase.**

## Performance

- **Duration:** ~35 min
- **Completed:** 2026-07-07
- **Tasks:** 3 (all `type="auto"`)
- **Files created:** 4 · **Files modified:** 3

## Accomplishments

- **`classify/coverage.py` (FR-C2 + D3-12):**
  - `tier1_coverage(conn)` — `total_keep` / `placed` / `remainder` / `coverage_pct` / `meets_target` (≥80%) + per-bucket object/byte volume. Read-only, catalog-only.
  - `taxonomy_fit_report(conn)` — per-bucket volume + `needs_review_sample` of "poorly-fitting" placements (top-level bucket, no enumerated second-level) with `poorly_fitting` count. Flags misfits, never invents a folder (D3-13).
  - `second_level_folders()` — parses the enumerated second-level folders per bucket from the shipped `config/taxonomy.md` fenced tree in BOTH forms it uses (brace list `documents/{…}` and indented children `memories/`→`photos/…`); variable placeholders (`<person>`, `<YYYY_name>`) excluded. Not hard-coded in Python.
- **`commands/classify.py` + `cli.py` (FR-C1 surface):** the single `classify` verb. `--tier1 <slug>` resolves the drive (clean `ClickException` on an unknown slug), runs `place_objects_tier1` through the single `CatalogWriter`, emits a `classify-tier1` audit event, commits, and reports the drive's placed vs. Tier-2-remainder counts. `--coverage` reads through a read-only WAL connection and renders the coverage + taxonomy-fit report as an aligned table or `--json` (with `coverage_pct` + `per_bucket` at the JSON top level).
- **D3-12 taxonomy v1 finalization:** `config/taxonomy.md` gains a "v1 finalization" section (nine top-level buckets frozen; second-level retained pending the real corpus; D3-13 restated; `prompt_version` byte-identical coupling recorded). `config/categories.toml` gains a Q-9 note on `date_plausibility` (bounds retained pending real capture dates).

## Task Commits

1. **Task 1: Coverage harness + D3-12 taxonomy-fit report** — `814bd89` (feat)
2. **Task 2: `classify --tier1` command + coverage report + cli wiring** — `5135ff9` (feat)
3. **Task 3: D3-12 taxonomy second-level finalization** — `b40513e` (docs)

## Files Created/Modified

- `src/diskarchiver/classify/coverage.py` — FR-C2 coverage + D3-12 fit report; taxonomy parser.
- `src/diskarchiver/commands/classify.py` — the `classify` verb (`run(config, slug, *, tier1, coverage, json_output)`).
- `src/diskarchiver/cli.py` — registered the `classify` verb (dupes/report block shape).
- `config/taxonomy.md` — v1 finalization section (D3-12).
- `config/categories.toml` — Q-9 date-plausibility review note.
- `tests/integration/test_tier1_coverage.py` — coverage ratio, per-bucket volume, needs-review sample (no invented folder), config-parsed enumeration, read-only, `@pytest.mark.slow` real-catalog hook.
- `tests/unit/test_classify_command.py` — placement rows written, idempotent re-run, slug required, unknown-slug clean error, coverage JSON/table, zero-before-placement.

## Decisions Made

- **Coverage semantics:** denominator = unique keep objects (disposition `keep`, no `skip:*`); numerator = keep objects with a Tier-1 placement row. Fixture = 2/4 = 50% (below the synthetic bar — expected; the real ≥80% bar is an end-of-phase human-check).
- **D3-13 in the report:** poorly-fitting = placed at a top-level bucket with no enumerated second-level folder; the report echoes the engine's category and never proposes a folder.
- **`--tier1` scope:** the engine is catalog-wide (placement is per unique dedup'd object); the slug validates/scopes rather than partitions the run.
- **D3-12 against the fixture:** real catalog is empty at freeze time, so the sanity-check ran on `m1_catalog`; no second-level or Q-9 change was warranted, so both were retained.

## Deviations from Plan

None — plan executed as written. Two clarifications where plan prose left a choice:

- The plan's coverage denominator ("unique keep objects") was implemented as *disposition-keep-and-not-skip*, matching the plan text literally; on the fixture this yields 4 keeps and a 50% figure, and the Task-1 acceptance test asserts `coverage_pct` equals the hand-computed 2/4 ratio.
- The plan says "call placement_rules over that drive's objects", but the 03-02 engine (`place_objects_tier1`) is catalog-wide (placement is per unique object). Implemented as: run the engine catalog-wide (idempotent), use the slug to validate the drive and scope the human summary. Documented in `commands/classify.py`.

## Known Stubs

None. `--coverage` renders live catalog data; `--tier1` writes real placement rows. No hardcoded/placeholder data paths. The `--tier2`/`--pilot`/`--vision` modes named in the docstring are intentionally deferred to later plans (03-05+) and are not stubbed here.

## Threat Model Compliance

- **T-3-05 (classify writes):** Tier-1 run reuses `place_objects_tier1`'s single-`CatalogWriter` parameterized path; the `classify-tier1` event is emitted while the writer is idle, then committed. `--coverage` uses a `db.connect_readonly` WAL connection (a stray write would raise — asserted in `test_report_is_read_only`).
- **T-3-06 (invented second-level folder):** the fit report never proposes a folder — it echoes the engine's category and flags `needs_review` (D3-13). The nine top-level buckets are frozen (asserted: `second_level_folders()` keys == `NINE_BUCKETS`).
- **T-3-03 (source immutability):** command and harness read catalog + the shipped taxonomy config only; no source-drive access.

## Issues Encountered

None functionally. The full non-slow suite is green (**425 passed, 3 skipped, 5 deselected**). Ruff flagged one **pre-existing** B007 in `tests/unit/test_bundles.py` (present at HEAD~3, unrelated to this plan) — logged in `deferred-items.md`, not fixed (out of scope).

## Next Phase Readiness

- The `classify` verb and coverage harness are the FR-C1 surface the Tier-2 plans (03-05+) extend (`--tier2`/`--pilot`/`--vision` land in `commands/classify.py`, no new cli verbs).
- The ≥80% Tier-1-coverage confirmation against the real M1 corpus is the open end-of-phase human-check; re-run `classify --coverage` once the corpus is scanned and adjust second-level folders / Q-9 date bounds (top level stays frozen).
- Any `config/taxonomy.md` edit bumps the Tier-2 `prompt_version` by design (byte-identical render); no Tier-2 rows exist yet, so nothing is superseded.

## Self-Check: PASSED

All four created files present on disk; all three task commits (`814bd89`, `5135ff9`, `b40513e`) exist in git history.

---
*Phase: 03-classification-m2*
*Completed: 2026-07-07*
