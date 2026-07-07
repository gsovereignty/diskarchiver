---
phase: 02-disposition-ingest-dedup-m1
plan: 07
subsystem: disposition
tags: [time-machine, tree-instances, force-keep, apfs, hfs+, platform-adapter, blake3, sqlite]

# Dependency graph
requires:
  - phase: 02-01
    provides: "tree_instances table (kind='backup:time-machine'), files.tree_instance_id column, incomplete flag (schema_m1.sql)"
  - phase: 02-02
    provides: "CatalogWriter single-writer seam, events.emit dual-write, treehash.compute_tree_hash Merkle fold"
  - phase: 02-04
    provides: "rules.KEEP_DOMINANCE_SQL Time Machine override branch (consumes the kind constant)"
  - phase: 02-08
    provides: "platform/base.py + platform/macos.py DestinationCapabilities/dest-probe additions (extended additively here)"
provides:
  - "Platform TM enumeration seam: TimeMachineSnapshot + is_time_machine_volume/list_time_machine_snapshots/mount_time_machine_snapshot (degrade defaults + macOS APFS impl)"
  - "disposition/timemachine.py detector: HFS+ + APFS recognizers recording tree_instances(kind='backup:time-machine'), member tagging, non-macOS no-op"
  - "is_protected_tree_member(kind) pure force-keep predicate for FR-C10 (consumed by 02-04 verdict + 02-12 capture)"
affects: [02-12-capture, 03-placement, 04-materialization-m3, retirement-proof]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Degrade-default Platform methods (False/[]/nullcontext(None)) mirroring inhibit_sleep/resolve_device_node so non-macOS adapters warn-and-skip with no override"
    - "Strict output-validation regex (_APFS_SNAPSHOT_NAME_RE) guards tool output before it reaches subprocess argv (analogous to _DEV_NODE_RE)"
    - "Detector produces + writes via single CatalogWriter; INSERT OR IGNORE + subquery-resolved UPDATE for order-independent, idempotent tree tagging"

key-files:
  created:
    - src/diskarchiver/disposition/timemachine.py
    - tests/unit/test_time_machine.py
    - tests/integration/test_time_machine_integration.py
  modified:
    - src/diskarchiver/platform/base.py
    - src/diskarchiver/platform/macos.py
    - src/diskarchiver/disposition/__init__.py

key-decisions:
  - "Non-macOS detection routed via platform.is_time_machine_volume returning False while a TM-shaped catalog layout exists -> one warning + zero rows (NG7)"
  - "APFS branch records one tree_instances row per snapshot (root_path='apfs-snapshot:<machine>/<stamp>') but does NOT tag files (snapshot files are not catalog rows in a detection-only pass); HFS+ members ARE catalogued so they are tagged"
  - "Integration test file renamed to a unique basename (test_time_machine_integration.py) to satisfy the repo's pytest prepend-importmode unique-basename convention"

patterns-established:
  - "TM member force-keep is an absolute override: is_protected_tree_member is pure/dependency-free so the disposition verdict SQL imports it without platform code"
  - "APFS snapshot member enumeration reuses read-only scan.walk + injected hash_file_fn; errored members fold the treehash sentinel (incomplete=1) rather than aborting the tree"

requirements-completed: [FR-S12]

# Metrics
duration: 38min
completed: 2026-07-07
---

# Phase 2 Plan 07: Time Machine Detection Summary

**macOS Time Machine detection (HFS+ Backups.backupdb inode-reuse walk + APFS `diskutil apfs listSnapshots`/`mount_apfs -s` read-only enumeration) recording one protected `tree_instances(kind='backup:time-machine')` per machine+snapshot, force-kept via `is_protected_tree_member`, with a never-`noowners` mount guard and a non-macOS warn-and-noop.**

## Performance

- **Duration:** ~38 min
- **Started:** 2026-07-07
- **Completed:** 2026-07-07
- **Tasks:** 2 (both `tdd="true"`)
- **Files modified:** 6 (3 created, 3 modified)

## Accomplishments
- Added the Platform Time Machine enumeration seam: a frozen `TimeMachineSnapshot` plus three methods with conservative degrade defaults on the base ABC (`False` / `[]` / `nullcontext(None)`), and the real macOS APFS implementation via `diskutil apfs listSnapshots -plist` (read-only) + a `mount_apfs -s` read-only context manager.
- Enforced the CVE-2020-9771 mitigation (T-02-07-03): the `mount_apfs` argv is constructed WITHOUT `-o noowners` and accepts no caller-supplied option string; a test asserts the token never appears in argv under any input, and the grep gate confirms 0 argv occurrences.
- Added `_APFS_SNAPSHOT_NAME_RE` output-validation (T-02-07-04): metacharacter/traversal-bearing snapshot names are dropped before they could reach argv.
- Built `disposition/timemachine.py`: the HFS+ `Backups.backupdb/<machine>/<snapshot>/…` recognizer records exactly one `tree_instances(kind='backup:time-machine')` per snapshot and tags every member's `files.tree_instance_id`; the APFS recognizer enumerates + read-only-mounts snapshots and records one row each.
- Delivered the pure `is_protected_tree_member` force-keep predicate; an end-to-end test proves a detected TM member inside a `skip:os` backup-tree directory still resolves to `keep` via `rules.compose_object_dispositions` (FR-C10/G1 — zero skips inside a TM tree).
- Proved the G-18a read-amplification defense (T-02-07-02): an integration test hardlinks a file across two snapshot dirs and asserts the 2nd sighting is flagged `FLAG_HARDLINK_DUP` by `scan.walk` (shared bytes read ~1×).

## Task Commits

TDD tasks (test → feat):

1. **Task 1: Platform TM enumeration seam** — `1feeaf4` (test) → `3320c36` (feat)
2. **Task 2: Time Machine detector** — `7754715` (test) → `0b71433` (feat)

## Files Created/Modified
- `src/diskarchiver/platform/base.py` — `TimeMachineSnapshot` dataclass + three degrade-default `Platform` methods (additive; 02-08's DestinationCapabilities untouched).
- `src/diskarchiver/platform/macos.py` — `_APFS_SNAPSHOT_NAME_RE`, pure `parse_apfs_snapshots_plist`, and macOS overrides (`is_time_machine_volume`, `list_time_machine_snapshots`, `mount_time_machine_snapshot`); read-only, degrades to `False`/`[]`/`None`, never `noowners`.
- `src/diskarchiver/disposition/timemachine.py` — detector, recognizers, `is_protected_tree_member`, `TIME_MACHINE_KIND`.
- `src/diskarchiver/disposition/__init__.py` — additive submodule mention.
- `tests/unit/test_time_machine.py` — platform seam + detector unit tests (13 tests).
- `tests/integration/test_time_machine_integration.py` — hardlink ~1× read + APFS read-only-mount recording (2 tests).

## Decisions Made
- **Non-macOS gate:** routed via `platform.is_time_machine_volume(mount)` returning `False` (the degrade default) while a TM-shaped catalog layout is present → emit one `tree-tm-skipped-nonmacos` event + zero rows (NG7). On real macOS the HFS+ `Backups.backupdb` dir at the attached mount makes the override return `True`.
- **APFS tagging:** the APFS branch records a `tree_instances` row per snapshot but does not tag `files.tree_instance_id` (a bare snapshot mount has no catalog `files` rows in a detection-only pass); HFS+ members are catalogued and therefore tagged. Full APFS capture wiring is 02-12.
- **`tree_hash_fn`/`hash_file_fn` injected:** so 02-12 can supply the canonical shared fold and the single-touch hasher; defaults are `treehash.compute_tree_hash` and `hasher.hash_file`.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] Integration test renamed to a unique basename**
- **Found during:** Task 2 (integration test collection)
- **Issue:** The plan named `tests/integration/test_time_machine.py`, but the repo runs pytest in the default *prepend* import mode with no `importmode` override, so a `test_time_machine.py` in both `tests/unit/` and `tests/integration/` collides (`import file mismatch`).
- **Fix:** Renamed the integration file to `tests/integration/test_time_machine_integration.py` (repo convention = unique basenames). No content change; `git mv` preserves history.
- **Files modified:** `tests/integration/test_time_machine_integration.py`
- **Verification:** `uv run pytest tests/unit/test_time_machine.py tests/integration/test_time_machine_integration.py -q` → 15 passed; full suite 244 passed / 3 skipped.
- **Committed in:** `0b71433` (Task 2 commit)

---

**Total deviations:** 1 auto-fixed (1 blocking).
**Impact on plan:** Cosmetic path change required for test collection under the existing pytest config. No scope creep; all acceptance criteria and threat mitigations delivered as written.

## Issues Encountered
None beyond the deviation above.

## Threat Model Compliance
- **T-02-07-01 (force-keep):** `is_protected_tree_member` + `files.tree_instance_id` tagging; end-to-end test asserts keep inside a `skip:os` dir. PASS.
- **T-02-07-02 (read amplification):** relies on `scan.walk` descend-once + `FLAG_HARDLINK_DUP`; integration test asserts 2nd hardlink sighting is flagged. PASS.
- **T-02-07-03 (mount_apfs privilege):** argv never contains `noowners`/`-o`; test + grep gate (0 argv occurrences). PASS.
- **T-02-07-04 (injection):** `_APFS_SNAPSHOT_NAME_RE` rejects metacharacter/traversal names before argv; parse test asserts drop. PASS.

## Verification
- Primary gate: `uv run pytest tests/unit/test_time_machine.py -x -q` → 13 passed.
- Task 2 gate: unit + integration → 15 passed.
- `uv run ruff check src/diskarchiver` → clean; full suite `uv run pytest tests/` → 244 passed, 3 skipped.
- Grep gates: `backup:time-machine` present verbatim in timemachine.py; `noowners` argv-count = 0.

## Known Stubs
None. The APFS-branch member tagging is intentionally deferred (files not catalogued in a detection-only pass; capture 02-12 wires it) — this is a documented scope boundary, not a stub blocking FR-S12 detection.

## Human Check (deferred to end-of-phase, real hardware)
- Attach a real multi-snapshot HFS+ Time Machine disk on macOS; confirm bytes-hashed ≈ used capacity (~1× read amplification, closes OR-8).
- Attach a real APFS Time Machine disk with Full Disk Access; confirm `diskutil apfs listSnapshots` enumeration and a successful read-only `mount_apfs -s`, one tree_instance per snapshot.

## Next Phase Readiness
- FR-S12 detection + force-keep complete; `is_protected_tree_member` and the platform seam are ready for 02-12 `capture` (APFS member tagging/teeing) and M3 FR-C10 folding.

## Self-Check: PASSED
- Files verified on disk: timemachine.py, test_time_machine.py, test_time_machine_integration.py, 02-07-SUMMARY.md.
- Commits verified in git: `1feeaf4`, `3320c36`, `7754715`, `0b71433`.

---
*Phase: 02-disposition-ingest-dedup-m1*
*Completed: 2026-07-07*
