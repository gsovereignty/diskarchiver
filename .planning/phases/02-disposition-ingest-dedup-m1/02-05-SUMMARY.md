---
phase: 02-disposition-ingest-dedup-m1
plan: 5
subsystem: disposition
tags: [blake3, merkle, zipfile, bundles, containers, tree-hash, python]

# Dependency graph
requires:
  - phase: 02-01
    provides: tree_instances migration (tree_hash BLOB, member_count, incomplete) + files.bundle_root/tree_instance_id columns
  - phase: 02-02
    provides: bundles.toml rule pack (suffix families, name_marker_bundles, flat_never_bundles) + load_rule_pack loader
provides:
  - "compute_tree_hash: deterministic Merkle identity for atomic multi-file units (order-independent, framing-safe, sentinel+incomplete on errored members)"
  - "classify_bundle: macOS bundle detection (is_dir+suffix, name+marker, flat_never short-circuit)"
  - "assemble_tree_instance: TreeInstanceRow descriptor + per-member bundle_root associations (atomic G-8)"
  - "zip_members / is_container: cheap central-directory enumeration + container=true decision (OR-3)"
affects: [02-12, capture, dedup, planner]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Pure detection/hashing modules (scan/signals.py shape): config injected, no DB, no source read/write; descriptors consumed by the single CatalogWriter (02-12)"
    - "Domain-separated BLAKE3 derive_key sentinel for unreadable members (completeness honesty, G1)"
    - "Length-delimited (relpath, digest) framing for collision-free Merkle folds"

key-files:
  created:
    - src/diskarchiver/disposition/treehash.py
    - src/diskarchiver/disposition/bundles.py
    - src/diskarchiver/disposition/containers.py
    - tests/unit/test_treehash.py
    - tests/unit/test_bundles.py
    - tests/unit/test_containers.py
  modified: []

key-decisions:
  - "kind vocabulary: suffix bundle → bundle:<ext> ; name+marker folder → bundle:<slug(name)> (whitespace→hyphen, lowercase)"
  - "BundleConfig.from_sections flattens ANY list-of-strings section (except flat_never_bundles) into the suffix set, so new families need no code change"
  - "zip_members returns None (not raise) on BadZipFile/OSError; only the zip family is enumerated (tar/7z/rar flagged container, ingested whole per OR-3)"
  - "_CONTAINER_SUFFIXES = {.mbox, .pst, .iso} for OR-3 whole-ingest families not reliably tagged 'archive' by MIME"
  - "errno folded as 8-byte little-endian (signed) via derive_key; errno None ≡ 0"

patterns-established:
  - "Frozen slotted dataclass descriptors (Member/TreeHashResult/BundleMatch/TreeInstanceRow/MemberAssociation) as the detection→persistence contract"
  - "TDD RED (test commit) → GREEN (feat commit) per task"

requirements-completed: [FR-S7, FR-S8]

# Metrics
duration: 22min
completed: 2026-07-07
---

# Phase 2 Plan 5: Bundle / Container Detection + Merkle Tree-Hash Summary

**Three pure detection modules that give each atomic multi-file unit a stable content identity: an order-independent, collision-framed BLAKE3 Merkle tree-hash (with a domain-separated sentinel + incomplete flag for unreadable members), macOS bundle detection (is_dir+suffix and name+marker), and zip central-directory container enumeration (OR-3 whole-ingest).**

## Performance

- **Duration:** ~22 min
- **Completed:** 2026-07-07
- **Tasks:** 3 (all TDD)
- **Files modified:** 6 created (3 modules + 3 test suites)

## Accomplishments
- `compute_tree_hash` — deterministic 32-byte Merkle identity over byte-lex-sorted `(relpath, digest)` members; length-delimited framing prevents `("a","b")`/`("ab","")` collisions; an errored member folds a `derive_key` sentinel (never a real content hash) and sets `incomplete=1` so partial trees can never be treated as cross-drive dedup matches (Q-29, G1).
- `classify_bundle` — `flat_never_bundles` short-circuit → is_dir+suffix → name+marker; the `is_dir` guard keeps flat `.pages`/`.band` files from being misread as packages (FR-S7, §12.4).
- `assemble_tree_instance` — one `TreeInstanceRow` per bundle with every member bound back via `bundle_root` (atomic-unit proof, G-8).
- `zip_members` / `is_container` — central-directory-only zip enumeration (no member byte extracted; zip-bomb-bounded) and the `container=true` decision for archive/flat_never/OR-3 families; tar/7z/rar flagged but never enumerated (FR-S8, OR-3).

## Task Commits

Each task was TDD (RED test → GREEN feat), committed atomically:

1. **Task 1: Merkle tree-hash** — `b459bc6` (test) → `5159bdd` (feat)
2. **Task 2: macOS bundle detection** — `ebb3f91` (test) → `2d55f08` (feat)
3. **Task 3: container detection** — `e53d883` (test) → `2ea30f9` (feat)

## Files Created/Modified
- `src/diskarchiver/disposition/treehash.py` — `Member`/`TreeHashResult` dataclasses, `unreadable_sentinel`, `compute_tree_hash`.
- `src/diskarchiver/disposition/bundles.py` — `BundleConfig.from_sections`, `BundleMatch`/`TreeInstanceRow`/`MemberAssociation`, `classify_bundle`, `assemble_tree_instance`.
- `src/diskarchiver/disposition/containers.py` — `zip_members`, `is_container`, `_CONTAINER_SUFFIXES`.
- `tests/unit/test_treehash.py`, `tests/unit/test_bundles.py`, `tests/unit/test_containers.py` — full behavior coverage (30 cases).
- `src/diskarchiver/disposition/__init__.py` — left intact (created by 02-04); not modified.

## Decisions Made
- See `key-decisions` frontmatter. Notably: kind vocabulary (`bundle:<ext>` / `bundle:<slug>`), config-driven suffix flattening, and the OR-3 `_CONTAINER_SUFFIXES` set for mail/disk-image families.

## Deviations from Plan

None - plan executed exactly as written. Zero new dependencies (stdlib `zipfile`/`os`/`struct`/`re` + pre-approved `blake3`).

## Issues Encountered
None.

## Threat Model Compliance
- **T-02-05-01** (atomic unit): `assemble_tree_instance` binds every member via `bundle_root`; test proves a `.photoslibrary` yields one `TreeInstanceRow` with all members associated.
- **T-02-05-02** (zip-bomb): `zip_members` reads only `infolist()`; corrupt/missing/dir → `None`, no extraction.
- **T-02-05-03** (completeness hole): errored member → `derive_key` sentinel + `incomplete=1`; test proves sentinel-distinctness and propagation.
- **T-02-05-04** (collision): length-delimited framing test proves `("a","b")` ≠ `("ab","")`.
- **T-02-05-05** (source mutation): no write-mode `open`, no `sqlite3`/writer import in any module (audit clean).
- **T-02-05-SC** (supply chain): zero new packages; no install task.

## Verification
- Primary gate `uv run pytest tests/unit/test_treehash.py tests/unit/test_bundles.py tests/unit/test_containers.py -q` → **30 passed**.
- `uv run ruff check src/diskarchiver/disposition/` → clean.
- Full `tests/unit` suite → **144 passed** (no regressions).
- No-source-write / no-DB audit → clean (`CatalogWriter` appears only in docstrings, no import).

## Next Phase Readiness
- Detection contract (`TreeInstanceRow`, `MemberAssociation`, `TreeHashResult`) is ready for the `capture` verb (02-12) to persist via the single `CatalogWriter` (`tree_instances` INSERT + `files.tree_instance_id`/`bundle_root` UPDATE + `FLAG_CONTAINER` set when `is_container`).
- No blockers.

## Self-Check: PASSED

---
*Phase: 02-disposition-ingest-dedup-m1*
*Completed: 2026-07-07*
