---
phase: 02-disposition-ingest-dedup-m1
plan: 01
subsystem: catalog
tags: [schema, migration, sqlite, dedup, retirement-gate, nfr-4]
requires: []
provides:
  - "catalog schema v2 (SCHEMA_VERSION==2): deferred §10 M1 tables/indexes/views"
  - "tree_instances / objects / classifications / plans / plan_items / exclusions"
  - "views: v_unaccounted, v_object_locations, v_dupes, v_drive_novelty, v_object_earliest_times"
affects:
  - "every Wave-2+ plan (04–15) reading/writing these tables and views"
tech-stack:
  added: []
  patterns:
    - "extend-never-migrate (R-OQ2): CREATE ... IF NOT EXISTS, no ALTER/rebuild, no rows"
    - "empty M3 tables (plans/plan_items) so v_unaccounted compiles (Pitfall 7)"
    - "covering idx_files_hash(hash, drive_id, size) drives dupes/novelty GROUP BY (NFR-4)"
key-files:
  created:
    - src/diskarchiver/catalog/schema_m1.sql
    - tests/unit/test_migration_002_m1.py
  modified:
    - src/diskarchiver/catalog/migrations.py
decisions:
  - "Four prose-defined views authored to select only (hash, drive_id, size) where possible so they stream off the covering idx_files_hash (NFR-4)."
  - "v_unaccounted copied verbatim from SPEC §10 lines 898–914; plans/plan_items created empty in the same migration so it compiles pre-M3."
metrics:
  duration: ~10m
  completed: 2026-07-07
requirements: [FR-D4, NFR-4]
---

# Phase 2 Plan 01: M1 Catalog Schema Migration 002 Summary

Migration 002 extends the M0 catalog to schema v2, creating every deferred SPEC §10
M1 table, index, and view (including the G1 retirement-gate view `v_unaccounted`) with
`CREATE ... IF NOT EXISTS` only — no ALTER, no rebuild, no rows.

## Status

COMPLETE. Verify gate green: `SCHEMA_VERSION==2`, all six M1 tables + four indexes +
five views present and queryable; 17/17 catalog unit tests pass; ruff clean.

## What Shipped

- **`catalog/schema_m1.sql`** — deferred §10 DDL:
  - Tables: `tree_instances` (+ non-SPEC-literal `incomplete INTEGER NOT NULL DEFAULT 0`,
    RESEARCH Pattern 4 / Q-29), `objects`, `classifications`, `plans` (empty),
    `plan_items` (empty), `exclusions`.
  - Indexes: `idx_trees_hash`, `idx_classifications_lookup`, `idx_plan_items_hash`,
    `idx_plan_items_tree` (`idx_scans_drive_status`/`idx_files_hash` already in M0 — not
    recreated).
  - Views: `v_unaccounted` (verbatim SPEC §10), `v_object_locations`, `v_dupes`,
    `v_drive_novelty`, `v_object_earliest_times`.
- **`catalog/migrations.py`** — added `_SCHEMA_M1_SQL`, `_migration_002_m1_tables`, and
  `(2, _migration_002_m1_tables)` to `_MIGRATIONS`; `apply()` runner and
  `CatalogTooNewError` left untouched; `SCHEMA_VERSION` recomputes to 2.
- **`tests/unit/test_migration_002_m1.py`** — six tests proving version bump,
  object presence + `incomplete` shape, extend-only row/column survival, idempotent
  re-apply, `v_unaccounted` compilation against empty `plan_items`, and index-driven
  query plans (no `SCAN files`).

## Key Files

- `/Users/gareth/git/diskarchiver/src/diskarchiver/catalog/schema_m1.sql`
- `/Users/gareth/git/diskarchiver/src/diskarchiver/catalog/migrations.py`
- `/Users/gareth/git/diskarchiver/tests/unit/test_migration_002_m1.py`

## Commits

- `4238f14` feat(02-01): add migration 002 with deferred §10 M1 schema
- `1bf0cf3` test(02-01): prove migration 002 extend-only, idempotent, index-driven

## Verification

- `SCHEMA_VERSION == 2` and `PRAGMA user_version == 2` after apply.
- All six M1 tables, four new indexes, five views present; each `SELECT * FROM <view>`
  executes without error.
- `tree_instances.incomplete`: `notnull=1`, `dflt_value=0`.
- Re-apply preserves seeded M0 rows byte-identically and leaves the `files` column set
  unchanged (files not rebuilt).
- EXPLAIN QUERY PLAN: dupes GROUP BY → `USING COVERING INDEX idx_files_hash`;
  classifications skip branch → `USING COVERING INDEX idx_classifications_lookup`;
  plan_items verified branch → `MULTI-INDEX OR` over `idx_plan_items_hash`/`_tree`;
  no `SCAN files` on any indexed branch.
- `uv run pytest -q tests/unit/test_migration_002_m1.py tests/unit/test_catalog.py` →
  17 passed. `uv run ruff check` → clean.

## Deviations from Plan

None — plan executed exactly as written.

## Known Stubs

None. `plans`/`plan_items` are intentionally created empty (M3 populates them); this is
a documented SPEC/RESEARCH requirement (Pitfall 7), not a stub — `v_unaccounted`'s
"verified in archive" branch correctly never matches pre-M3.

## Human-Check Items

None. Pure stdlib `sqlite3` DDL; no package installs, no external input, no runtime
mount interaction in this plan.

## Self-Check: PASSED

- src/diskarchiver/catalog/schema_m1.sql — FOUND
- src/diskarchiver/catalog/migrations.py — FOUND (contains `_migration_002_m1_tables`)
- tests/unit/test_migration_002_m1.py — FOUND
- commit 4238f14 — FOUND
- commit 1bf0cf3 — FOUND
