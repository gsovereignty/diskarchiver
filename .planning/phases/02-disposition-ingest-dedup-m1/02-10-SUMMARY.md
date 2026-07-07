---
phase: 02-disposition-ingest-dedup-m1
plan: 10
subsystem: disposition
tags: [gate-1, disposition, skip-manifest, dir-decisions, cascade, migration, fr-r4, tdd]

# Dependency graph
requires:
  - phase: 02-01
    provides: "migration 002 §10 schema — objects, classifications, tree_instances, v_unaccounted"
  - phase: 02-04
    provides: "Tier-1 proposed skip:<reason> classifications (tier='rule', status='proposed') + keep-dominance + FR-C9 vocabulary/reason_precedence"
provides:
  - "migration 003: dir_decisions Gate-1 verdict ledger (directory-granularity, D2-18)"
  - "disposition/decisions.py — pure cascade resolver (most-specific-path-wins, child-override) + keep-dominance skip materializer with D2-04 sensitive/TM override"
  - "disposition/manifest.py — collapsible impact-sorted directory-tree render + COMPLETE never-truncated per-drive skip manifest file (D2-16/D2-17)"
  - "commands/approve.py + commands/reject.py — approve-skip / --defer / reject-keep verdicts as classification status transitions + FR-R4 events (atomic)"
  - "approved-skip classifications feed v_unaccounted branch (b) — the FR-V3 retirement proof surface"
affects: [02-13, retirement-proof, gate-1-ux]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Extend-never-migrate (R-OQ2): migration 003 CREATE ... IF NOT EXISTS only, SCHEMA_VERSION bumped to 3"
    - "Pure resolver + writer split (mirrors rules.py/signals.py): resolve_verdict/build_tree are DB-free and unit-testable with injected rows"
    - "Decision = record_decision + materialize_skips + events.emit + conn.commit — one atomic transition (DD-7, §8.6.1, FR-R4)"
    - "Terminal-first render (no rich): _render_fleet width idiom; complete-file path always printed so nothing is hidden (D2-17)"

key-files:
  created:
    - src/diskarchiver/catalog/schema_dir_decisions.sql
    - src/diskarchiver/disposition/decisions.py
    - src/diskarchiver/disposition/manifest.py
    - tests/unit/test_dir_decisions.py
    - tests/unit/test_manifest.py
    - tests/integration/test_gate1_approval.py
  modified:
    - src/diskarchiver/catalog/migrations.py
    - src/diskarchiver/commands/approve.py
    - src/diskarchiver/commands/reject.py
    - tests/unit/test_migration_002_m1.py
    - tests/unit/test_cli_verbs.py

key-decisions:
  - "dir_decisions is a NEW directory-granularity ledger (not a SPEC §10 table): the durable home for the D2-01 decision surface and §8.6.1 decision group; per-object retirement-proof rows still live in classifications (materialized as tier='manual', status='approved')."
  - "Cascade prefix logic compares POSIX components, never raw strings (Backup/Doc is not a prefix of Backup/Documents); most-specific (longest-prefix) verdict wins → child-override."
  - "materialize_skips reconciles the whole drive on every decision (keep-dominance under the current dir_decisions set) and supersedes prior approved manual skip rows first, so reject/defer child-override removes now-kept objects from v_unaccounted's approved-skip branch."
  - "Selector grammar '<slug>[:<dir>]' (slugs never contain ':'); --defer/--all are keyword args on approve.run — cli.py (owned by 02-02) is untouched, so those flags are not yet CLI-wired."

requirements-completed: [FR-C9, FR-R4]

# Metrics
duration: ~45min
completed: 2026-07-07
---

# Phase 2 Plan 10: Gate-1 Skip-Manifest Review + approve/reject/defer Summary

**Directory-granularity Gate-1: a collapsible impact-sorted skip-manifest directory tree plus a complete never-truncated per-drive manifest file (D2-16/D2-17), backed by a new `dir_decisions` ledger + pure cascade resolver (most-specific-path-wins child-override, D2-18), where each approve-skip/reject-keep/defer verdict is a `classifications` status transition plus an FR-R4 event committed atomically — turning machine-proposed Tier-1 skips into the `approved` disposition rows `v_unaccounted` cites at retirement (FR-V3), while sensitive objects and Time Machine members can never be approved-away (D2-04).**

## Status

COMPLETE. Primary gate green: `uv run pytest tests/unit/test_dir_decisions.py -x -q` → 14 passed. Full plan suite (`test_dir_decisions.py test_manifest.py test_gate1_approval.py`) → 30 passed. Full quick suite → 320 passed, 6 deselected (no regression). Ruff clean across the plan surface.

## What Shipped (task by task, TDD RED → GREEN)

- **Task 1 — `dir_decisions` ledger + cascade resolver.** `schema_dir_decisions.sql` (migration 003; `SCHEMA_VERSION` → 3) creates the CHECK-constrained `dir_decisions` table + `idx_dir_decisions_lookup`. `disposition/decisions.py`: `resolve_verdict` (pure, longest-component-prefix wins, child-override), `record_decision` (supersede-then-insert → one active row per node), `materialize_skips` (keep-dominance under the current dir_decisions set; D2-04 sensitive/TM absolute override; supersedes prior approved manual rows so reject/defer removes now-kept objects).
- **Task 2 — collapsible manifest + complete file.** `disposition/manifest.py`: `build_tree`/`render_tree` (pure; uniform subtree collapses to one line, mixed stays expanded, siblings sort by bytes↓ then count↓ then path); `proposed_skips` SQL excludes sensitive/TM in-query; `write_manifest_file` writes EVERY skip-containing directory (one line each, exact integers, never top-N) destination-side; `render` always prints the complete-file path. `SensitiveInManifestError` is a defense-in-depth tripwire (T-02-10-03).
- **Task 3 — approve / reject / defer commands.** `commands/approve.py` (`<slug>:<dir>` selector, `approve-skip` + `--defer`, `--all` over top-level groups) and `commands/reject.py` (`reject-keep`, child-override) each do `record_decision` → `materialize_skips` → `events.emit` → `conn.commit()` as one atomic transition, then re-render the manifest. Unknown slug → clean `ClickException`.

## Task Commits

1. Task 1: `c00ce56` (test RED — schema + migration + tests), `64608f8` (feat GREEN — decisions.py + version-agnostic 02-01 migration test)
2. Task 2: `375302b` (test RED), `c1d5c69` (feat GREEN — manifest.py)
3. Task 3: `49b8ded` (test RED), `07a8dcf` (feat GREEN — approve.py + reject.py)
4. Cross-cutting: `b29c408` (test — approve/reject no longer stubs), `95b885b` (style — ruff E501 wrap)

## Verification

- `PRAGMA user_version == 3` on a fresh-migrated catalog; `dir_decisions` table + index present with CHECK-constrained verdict/status.
- Cascade gate: approve-`Backup` + reject-`Backup/Docs` → `Backup/Windows/x` skipped, `Backup/Docs/y` kept (proven in both unit and integration).
- Completeness gate (T-02-10-01): manifest file skip-directory line count == distinct skip-containing-directory count queried from the catalog (asserted on 37 dirs, more than any plausible top-N).
- D2-04 (T-02-10-03): sensitive object appears in neither the tree render nor the file; feeding a sensitive/TM sighting to `build_tree` raises `SensitiveInManifestError`; `materialize_skips` writes zero skip rows for a sensitive/TM object under an approve-skip directory.
- FR-R4 (T-02-10-04): each decision emits exactly one event; `events` row count == JSONL line count (dual-write equality asserted).
- FR-V3 retirement proof: an approved object drops out of `v_unaccounted`; a deferred one does not.
- `uv run ruff check src/diskarchiver/disposition src/diskarchiver/commands/approve.py src/diskarchiver/commands/reject.py src/diskarchiver/catalog/migrations.py` → clean.

## Deviations from Plan

### Auto-fixed blocking issues (Rule 3 — directly caused by this plan's changes)

**1. [Rule 3 - Blocking] Stale version assertions in the 02-01 migration test**
- **Found during:** Task 1 (GREEN).
- **Issue:** Bumping `SCHEMA_VERSION` to 3 broke three assertions in `tests/unit/test_migration_002_m1.py` that hardcoded `== 2` (the latest version at 02-01 time).
- **Fix:** Made those assertions version-agnostic (`migrations.SCHEMA_VERSION`) so they prove migration 002's tables/idempotence/extend-only properties without re-breaking on any future forward-only migration. Migration 002's intent is unchanged.
- **Files modified:** `tests/unit/test_migration_002_m1.py`. **Commit:** `64608f8`.

**2. [Rule 3 - Blocking] approve/reject no longer not-yet-implemented stubs**
- **Found during:** post-Task-3 full-suite run.
- **Issue:** `tests/unit/test_cli_verbs.py::test_each_stub_resolves_and_reports_not_implemented` asserted approve/reject still emit the stub message; this plan filled those `run()` bodies (as instructed).
- **Fix:** Dropped approve/reject from the stub parametrization (added a dated NOTE mirroring the existing 02-08/02-11/02-14 precedents); they remain asserted in `--help` and are exercised by `test_gate1_approval.py`.
- **Files modified:** `tests/unit/test_cli_verbs.py`. **Commit:** `b29c408`.

### Design choices within plan latitude

- **Selector grammar.** `cli.py` (owned by 02-02, explicitly off-limits) registers `approve`/`reject` with a single `selector` positional. `approve.run`/`reject.run` therefore parse `<slug>:<dir>` (slugs never contain `:`); `--defer` and `--all` are keyword-only args on `approve.run` (default off) so the existing `impl.run(config, selector)` delegation keeps working. Wiring those flags into `cli.py` is a follow-up owned by 02-02.
- **`materialize_skips` reconciles the whole drive** on every decision rather than a decision-scoped delta — simplest correct implementation of keep-dominance + child-override, and O(objects) is well within the M1 unit/test envelope. It supersedes prior approved manual rows first so re-deciding never accretes a second active row.
- **decision_group / source.** `dir_decisions.source='manual'` (human Gate-1 verdict); `dir_decisions.decision_group` = the backing Tier-1 rule id; materialized `classifications.source = decision_group` (per behavior), `tier='manual'`, coexisting with 02-04's `tier='rule'` proposed rows via the composite PK (cross-tier: manual > rule).

## Authentication Gates

None. No package installs (stdlib `sqlite3` + existing deps only; T-02-10-SC accept). No external input, no runtime mount interaction.

## Known Stubs

None. `--defer`/`--all` are fully implemented on `approve.run` and tested; their absence from `cli.py` is a documented 02-02-owned follow-up, not a stub in this plan's surface.

## Threat Flags

None. No new network endpoints or auth paths. The manifest file is written destination-side only (NFR-1); all SQL is parameterized (ASVS V5 / T-02-10-05); the four `mitigate` dispositions in the plan's register (T-02-10-01 completeness, -02 cascade child-override, -03 sensitive/TM filter + tripwire, -04 FR-R4 dual-write) are all implemented and test-proven.

## Self-Check: PASSED

- src/diskarchiver/catalog/schema_dir_decisions.sql — FOUND
- src/diskarchiver/disposition/decisions.py — FOUND
- src/diskarchiver/disposition/manifest.py — FOUND
- src/diskarchiver/commands/approve.py / reject.py — FOUND (real bodies)
- tests/unit/test_dir_decisions.py / test_manifest.py / tests/integration/test_gate1_approval.py — FOUND
- Commits c00ce56, 64608f8, 375302b, c1d5c69, 49b8ded, 07a8dcf, b29c408, 95b885b — all in git log.
