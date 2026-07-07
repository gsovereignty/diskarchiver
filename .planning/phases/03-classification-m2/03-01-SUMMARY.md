---
phase: 03-classification-m2
plan: 01
subsystem: testing
tags: [toml, rule-pack, blake3, sqlite, pytest, fixtures, tier1]

# Dependency graph
requires:
  - phase: 01-walking-skeleton
    provides: catalog.db.connect, migrations.apply, RulePack loader (config.load_rule_pack), FILE_UPSERT_SQL
  - phase: 02-disposition-ingest-dedup-m1
    provides: schema_m1.sql (objects/files/tree_instances/classifications), disposition/rules.py classification shape, TOML rule packs (D2-22)
provides:
  - "config/categories.toml — FR-C2 Tier-1 seed loadable via load_rule_pack('categories') with version=1 + content_hash, zero new dependency"
  - "tests/fixtures/catalog_m1.py — deterministic build_m1_catalog(path) factory for the whole Phase-3 Tier-1/llm test surface"
  - "m1_catalog pytest fixture (conftest.py) wired to the factory"
affects: [placement_rules, tree_verdict, provenance, llm-provider, pilot, estimate]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "categories seed is a versioned TOML rule pack (D2-22) loaded through the existing fail-closed load_rule_pack"
    - "catalog-side synthetic corpus factory (no on-disk source tree) for LLM/Tier-1 unit tests"

key-files:
  created:
    - config/categories.toml
    - tests/fixtures/catalog_m1.py
  modified:
    - tests/conftest.py

key-decisions:
  - "TOML has no null literal: former YAML `null` tier1_category_map destinations (docs_*, archives|disk_images) represented as empty string \"\" meaning route-to-Tier-2, documented inline"
  - "tier1_category_map keys with +/*/| chars are TOML quoted keys, preserving the YAML key names byte-for-byte so downstream lookups are unchanged"
  - "categories.yaml left in place (not deleted) until the toml is proven in a later plan"
  - "M1 fixture is catalog-side only (no real source tree) — distinct from fixtures/multi_drive.py — because Phase-3 unit tests read only catalog rows"

patterns-established:
  - "Pattern: deterministic catalog fixture — real BLAKE3 digests of fixed labels, constant sizes, single _TS timestamp ⇒ byte-reproducible row counts for exact-count assertions"
  - "Pattern: reuse FILE_UPSERT_SQL canonical column order for fixture file rows (single-writer discipline, matches real scan pipeline)"

requirements-completed: [FR-C1, FR-C2]

# Metrics
duration: ~15min
completed: 2026-07-07
---

# Phase 3 Plan 01: Tier-1 seed TOML + synthetic M1-catalog fixture Summary

**Ported the FR-C2 Tier-1 rule seed from YAML to a versioned `categories.toml` (loads through the existing `load_rule_pack`, zero new deps) and built a deterministic catalog-side `build_m1_catalog` factory + `m1_catalog` fixture modelling the M1 shape incl. the two D3-04 force-override populations.**

## Performance

- **Duration:** ~15 min
- **Completed:** 2026-07-07
- **Tasks:** 2
- **Files modified:** 3

## Accomplishments
- `config/categories.toml` — byte-faithful port of the v0 `categories.yaml` seed (all extension→kind arrays, `sidecars`, `tree_root_markers`, `date_plausibility`, `tier1_category_map`), loading via `load_rule_pack("categories")` with `version == 1` and a BLAKE3 `content_hash`, using stdlib `tomllib` only — no new dependency.
- `tests/fixtures/catalog_m1.py::build_m1_catalog(path)` — a fully-migrated (`user_version == SCHEMA_VERSION`) catalog with 14 objects spanning Tier-1 kinds (image_raw, email, executables_installers) and Tier-2 fall-through kinds (docs_office, archives), cross-drive duplicate sightings, repeated parent dirs (`finance/`, `invoices/`, `photos/`) for FR-Q4 provenance, a `sensitive=1` object (FR-S11), a `backup:time-machine` tree with a wired member file (FR-C10), and 5 M1 `stage='disposition',tier='rule'` classifications.
- `m1_catalog` conftest fixture yielding a freshly built catalog and closing it on teardown, available to every Phase-3 test.

## Task Commits

Each task was committed atomically:

1. **Task 1: Convert categories.yaml → categories.toml (D2-22/A4)** — `fa12e67` (feat)
2. **Task 2: Synthetic M1-catalog fixture + conftest wiring** — `5792858` (test)

## Files Created/Modified
- `config/categories.toml` - FR-C2 Tier-1 seed as a versioned TOML rule pack (null→"" for Tier-2-routed kinds).
- `tests/fixtures/catalog_m1.py` - Deterministic `build_m1_catalog(path)` synthetic-M1-catalog factory.
- `tests/conftest.py` - Added the `m1_catalog` fixture (lazy import, closed on teardown).

## Decisions Made
- Represented the former YAML `null` `tier1_category_map` destinations (`docs_*`, `archives|disk_images`) as the empty string `""` (TOML has no null), documented inline as "route to Tier-2, no Tier-1 destination".
- Kept the `tier1_category_map` key names identical to the YAML by using TOML quoted keys for `+`/`*`/`|` characters, so downstream lookups (`p.sections['tier1_category_map']['image_raw']`) are unchanged.
- Left `categories.yaml` in place (per plan) — a later plan may remove it once the TOML is proven in production paths.
- Built the M1 fixture as a catalog-side-only corpus (no real on-disk source tree, unlike `fixtures/multi_drive.py`) since the Phase-3 Tier-1/LLM unit tests read only catalog rows.

## Deviations from Plan

None - plan executed exactly as written.

## Issues Encountered
None. Full non-slow suite green (358 passed, 3 skipped), ruff clean, `pyproject.toml` unchanged (no new dependency — threat T-3-SC mitigation confirmed).

## Threat Model Compliance
- **T-3-05 (rule-pack tampering):** `categories.toml` is parsed only through the fail-closed `load_rule_pack` (stdlib `tomllib`, `RulePackError` on malformed) — no `eval`, shell, or network.
- **T-3-SC (new dependency):** verified zero change to `pyproject.toml` / `uv.lock`.

## Next Phase Readiness
- The Tier-1 seed now loads through the production config loader, ready for the placement rules engine (03-02+) to consume `tier1_category_map`.
- The `m1_catalog` fixture is the shared substrate for every downstream Phase-3 unit test (coverage, tree-verdict, provenance, idempotency) with no real model or drive required.

## Self-Check: PASSED

All created files present on disk; both task commits (`fa12e67`, `5792858`) exist in git history.

---
*Phase: 03-classification-m2*
*Completed: 2026-07-07*
