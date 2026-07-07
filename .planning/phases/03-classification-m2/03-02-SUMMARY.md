---
phase: 03-classification-m2
plan: 02
subsystem: classification
tags: [tier1, placement, taxonomy, provenance, sqlite, catalog-writer, pytest, tdd]

# Dependency graph
requires:
  - phase: 02-disposition-ingest-dedup-m1
    provides: "disposition/rules.py shape (skip-guard, precedence, DELETE-then-UPSERT), classifications table, CatalogWriter single-writer discipline, events.emit"
  - phase: 03-classification-m2
    plan: 01
    provides: "config/categories.toml (tier1_category_map) loadable via load_rule_pack('categories'); m1_catalog fixture"
provides:
  - "classify/placement_rules.py — FR-C2 Tier-1 deterministic placement engine (stage='placement', tier='rule', ON CONFLICT(hash,stage,tier,source)), closed NINE_BUCKETS guard, kind→bucket + Pitfall-7 path-signal doc rules, idempotent DELETE-then-UPSERT"
  - "classify/provenance.py — FR-Q4 ranked parent-directory aggregation per object (ranked_dirs + provenance_for_hashes), read-only, catalog-only"
  - "classify/ package __init__"
affects: [tree_verdict, llm-prompt-builder, pilot, coverage-harness, classify-command]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Tier-1 placement mirrors disposition/rules.py: pure per-object classify + single-writer parameterized ON CONFLICT upsert, DELETE-then-UPSERT for idempotency"
    - "closed-vocabulary guard (place()) validates only the frozen top-level bucket, leaving second-level open (D3-12)"
    - "path-provenance follows dedup/reports.py: named-SQL + read-only conn + Python-side parent-dir split (portable SQL) + _hexit output-boundary encoding"

key-files:
  created:
    - src/diskarchiver/classify/__init__.py
    - src/diskarchiver/classify/placement_rules.py
    - src/diskarchiver/classify/provenance.py
    - tests/unit/test_placement_rules.py
    - tests/unit/test_provenance.py
  modified: []

key-decisions:
  - "category stores the full mapped taxonomy node (e.g. 'library/software'); dest_suggestion mirrors it; the NINE_BUCKETS guard validates only the top-level segment"
  - "path-signal doc rules match a token as a case-insensitive substring of the drive-relative parent path (so 'invoices/' matches 'invoice'); doc-family kinds (docs_*) only, never rerouting a non-doc image (Pitfall-7 + camera-EXIF safety)"
  - "composite tier1_category_map keys (image_raster+exif_camera, video+camera_metadata, audio+music_tags) never match a bare recorded kind — those richer-signal rules are a later path, not a bare-kind guess"
  - "the engine DELETEs prior placement/rule rows for the ENTIRE live working set (not just placed hashes) so a verdict change that now places nothing cannot leave a stale row"
  - "ranked_dirs returns the full drive-relative parent path as the directory token (per the plan's _parent_and_name idiom), ranked by frequency then name"

patterns-established:
  - "classify/ is the placement sibling of disposition/ — same purity + single-writer + audit-event discipline"

requirements-completed: [FR-Q4, FR-C2]

# Metrics
duration: ~30min
completed: 2026-07-07
---

# Phase 3 Plan 02: Tier-1 placement engine + FR-Q4 path-provenance Summary

**Built the FR-C2 deterministic Tier-1 placement engine (`classify/placement_rules.py`) — a closed-nine-bucket, idempotent, catalog-only mirror of `disposition/rules.py` that places ≥unambiguous unique objects via `categories.toml`'s `tier1_category_map` plus RESEARCH Pitfall-7 path-signal document rules — and the FR-Q4 `classify/provenance.py` ranked parent-directory aggregation that supplies the Tier-2 prompt's directory signal, both TDD'd against the `m1_catalog` fixture.**

## Performance

- **Duration:** ~30 min
- **Completed:** 2026-07-07
- **Tasks:** 2 (both TDD: RED test commit → GREEN implementation commit)
- **Files created:** 5 · **Files modified:** 0

## Accomplishments

- **`classify/placement_rules.py` (FR-C2):**
  - `NINE_BUCKETS` = the frozen nine top-level taxonomy roots; `place(category)` validates only the top-level segment and raises `ValueError` for anything outside the nine, so an invented bucket can never reach `classifications.category` (threat T-3-06).
  - `classify_object(kind, parent_dirs, tier1_map)` — pure per-object decision: kind rule from `tier1_category_map` (`""` ⇒ Tier-2 remainder), else a doc-family-only path-signal rule (`finance/tax/invoice/receipts/medical/legal → documents`). Fixed precedence (kind rule before path rule; path tokens in a fixed order) makes the verdict independent of set/dict iteration order.
  - `place_objects_tier1(conn, writer, categories)` — reads every live sighting (`files.kind` + `files.path`) while the writer is idle, resolves kind + parent-dir set in Python, emits a `placement-tier1` audit event, then submits a DELETE of all prior `stage='placement' tier='rule'` rows for the working set followed by the UPSERT of the placed subset through the single `CatalogWriter`. Returns the count placed (7 over the fixture).
- **`classify/provenance.py` (FR-Q4):**
  - `ranked_dirs(conn, hash)` — read-only, SELECT-only; ranked `(parent_dir, count)` by descending frequency, ties by ascending name; excludes missing sightings (`missing_since_scan_id NOT NULL`); parent-dir split done in Python for portable SQL.
  - `provenance_for_hashes(conn, hashes)` — batch dict keyed by hex-encoded hash (the `reports.py` `_hexit` output-boundary convention) for the Tier-2 prompt builder.

## Task Commits

Each task committed atomically as a TDD RED→GREEN pair:

1. **Task 1: Tier-1 placement engine (FR-C2)** — `8375b35` (test, RED) → `bbb9b9a` (feat, GREEN)
2. **Task 2: FR-Q4 path-provenance aggregation** — `96a14bb` (test, RED) → `203e90f` (feat, GREEN)

## Files Created

- `src/diskarchiver/classify/__init__.py` — classify package doc/marker.
- `src/diskarchiver/classify/placement_rules.py` — FR-C2 Tier-1 deterministic placement engine.
- `src/diskarchiver/classify/provenance.py` — FR-Q4 ranked directory-name aggregation.
- `tests/unit/test_placement_rules.py` — 13 tests: closed-vocab guard, kind mapping, path-signal reroute, image-not-rerouted, precedence determinism, coverage count, idempotency.
- `tests/unit/test_provenance.py` — 5 tests: frequency ranking, tie-break, missing-sighting exclusion, read-only-only, hex-keyed batch.

## Decisions Made

- `category` stores the full mapped taxonomy node (`library/software`); `dest_suggestion` mirrors it; the guard validates only the frozen top-level.
- Path-signal doc tokens match as case-insensitive substrings of the drive-relative parent path (so `invoices/` matches `invoice`), restricted to `docs_*` families — never rerouting a non-document image (Pitfall-7 + camera-EXIF safety).
- Composite `tier1_category_map` keys (`image_raster+exif_camera`, etc.) intentionally never match a bare recorded `kind` — richer-signal reroutes are a later path, not a bare-kind guess (keeps a plain scanned image out of `memories/photos` on ext alone).
- The engine deletes prior placement/rule rows for the entire live working set (not just placed hashes), so a verdict change that now places nothing cannot leave a stale row (stronger idempotency than strictly required).

## Deviations from Plan

None functionally. Two clarifications where plan prose was illustrative:
- The Task-1 behavior text names a "`code`-only object … source='rule:tier1:executables_installers'"; the source id and mapping (`executables_installers → library/software`) make clear the example is the `executables_installers` kind — implemented against the actual `tier1_category_map` (a bare `code` kind is unmapped and correctly gets no Tier-1 row).
- Task-2's illustrative example (`finance/2019/a.pdf → finance`) implies top-level-component grouping, but the action explicitly specifies the `_parent_and_name` idiom (immediate parent path). Implemented the explicit instruction; the `m1_catalog` acceptance object (`quarterly-report` at `finance/quarterly-report.docx`) yields the intended `[("finance", 2)]` under this scheme.

## Issues Encountered

None. Full non-slow suite green (**376 passed, 3 skipped**, 4 deselected); ruff clean; `pyproject.toml`/`uv.lock` unchanged (zero new dependency).

## Threat Model Compliance

- **T-3-05 (classifications-write tampering):** all writes go through the single `CatalogWriter` with parameterized module-constant SQL; hashes/categories are bound params, never interpolated.
- **T-3-03 (source immutability):** both modules read catalog rows only — no source-drive read, no filesystem access. Asserted in `test_provenance.py` by running `ranked_dirs` over a `db.connect_readonly` connection (any write would raise).
- **T-3-06 (invented taxonomy bucket):** `place()` raises `ValueError` before any write when a category's top level is outside `NINE_BUCKETS`; `test_no_category_ever_outside_the_nine_buckets` asserts no placement row escapes the frozen nine.

## Verification

- `pytest -m "not slow" -x` → 376 passed, 3 skipped.
- `grep` confirms placement SQL uses `stage='placement'` (VALUES + DELETE) and `ON CONFLICT(hash, stage, tier, source)`.

## Next Phase Readiness

- 03-03 can build the `classify --tier1` verb + ≥80% coverage harness directly on `place_objects_tier1`.
- The Tier-2 prompt builder (03-05+) consumes `provenance.provenance_for_hashes` for the fenced untrusted-input directory signal; `tree_verdict.py` reuses the same closed-vocab + single-writer discipline established here.

## Self-Check: PASSED

All five created files present on disk; all four task commits (`8375b35`, `bbb9b9a`, `96a14bb`, `203e90f`) exist in git history.

---
*Phase: 03-classification-m2*
*Completed: 2026-07-07*
