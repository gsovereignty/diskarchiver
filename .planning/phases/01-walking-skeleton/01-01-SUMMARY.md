---
phase: 01-walking-skeleton
plan: 01
subsystem: database
tags: [python, uv, sqlite, wal, blake3, click, diskutil, smart, platform-adapter, tdd]

# Dependency graph
requires: []
provides:
  - "Installable diskarchiver console script (uv/PEP 621) with a click group exposing --config (D-16) + flat verbs register/attach/scan/status (D-01)"
  - "WAL SQLite catalog module: M0 §10 schema (devices/drives/scans/files/events/files_history), UNIQUE(drive_id, path) (R-OQ1), full §10 files columns with M0-vs-M1 labels (R-OQ2), idx_files_hash"
  - "drives attachment-binding columns mount_point/attached_at (FR-D3a/B1) + free_bytes (FR-D1/B2)"
  - "Single dedicated writer thread (bounded queue, 500-row/5-s batched commits)"
  - "Forward-only PRAGMA user_version migrations (refuses newer catalog)"
  - "events.emit() audit-row helper (ISO-8601 UTC, in caller's transaction)"
  - "config.load() with baked defaults (catalog path, default+optical health profiles, pipeline params) + TOML override (D-15/D-16)"
  - "Platform ABC + macOS adapter (FR-D1 identity incl free space, SMART tri-state, birthtime) + skeletal Linux/Windows adapters (DD-11)"
  - "RED end-to-end skeleton test (goes GREEN in Plan 01-02)"
affects: [01-02, 01-03, 01-04, 01-05, 01-06, 01-07]

# Tech tracking
tech-stack:
  added: [blake3, click, puremagic, pyexiftool, pytest, ruff, "uv (Python 3.13)"]
  patterns:
    - "Single dedicated catalog writer thread + bounded queue (RESEARCH Pattern 1)"
    - "Catalog-as-checkpoint schema (UNIQUE(drive_id, path) + ON CONFLICT upsert)"
    - "Platform adapter as the only OS boundary (DD-11); pure parse fn for testability"
    - "Config baked defaults + TOML overlay (no file needed to run)"

key-files:
  created:
    - pyproject.toml
    - src/diskarchiver/cli.py
    - src/diskarchiver/config.py
    - src/diskarchiver/events.py
    - src/diskarchiver/catalog/schema.sql
    - src/diskarchiver/catalog/db.py
    - src/diskarchiver/catalog/writer.py
    - src/diskarchiver/catalog/migrations.py
    - src/diskarchiver/platform/base.py
    - src/diskarchiver/platform/macos.py
    - tests/conftest.py
    - tests/integration/test_skeleton_e2e.py
    - tests/unit/test_catalog.py
    - tests/unit/test_platform.py
  modified: []

key-decisions:
  - "hw_serial left best-effort/NULL from diskutil volume info; device serial via IOKit/smartctl deferred to a later plan (FR-D1)"
  - "FK from files.tree_instance_id to tree_instances omitted in M0 (that table is created in Phase 2); column present and NULL (R-OQ2)"
  - "db.connect uses check_same_thread=False so the single writer thread owns the write connection; single-writer discipline (not thread affinity) serializes writes"

patterns-established:
  - "Pattern 1: one CatalogWriter thread drains a bounded queue, executemany + commit per 500 rows / 5 s"
  - "Pattern 2: parse_diskutil_plist is a pure function so identity parsing is unit-tested against captured plist fixtures without subprocess"

requirements-completed: [FR-D1, NFR-1]

# Metrics
duration: ~40min (incl. one transient API-529 resume mid-Task-2)
completed: 2026-07-06
---

# Phase 1 Plan 01: Walking Skeleton Foundation Summary

**uv/PEP 621 package with a click `--config` CLI, a single-writer WAL SQLite catalog on the §10 M0 schema (UNIQUE(drive_id, path) + binding/free-space columns), and a macOS Platform adapter capturing full FR-D1 identity incl free space and SMART tri-state — with a RED end-to-end skeleton test staged for Plan 01-02.**

## Performance

- **Duration:** ~40 min (interrupted once by a transient API 529 mid-Task-2, resumed cleanly)
- **Completed:** 2026-07-06
- **Tasks:** 3
- **Files modified:** 22 created (incl. uv.lock)

## Accomplishments

- Installable `diskarchiver` console script; CLI group exposes top-level `--config` (D-16) and the flat verbs register/attach/scan/status (D-01), running with no config file via baked defaults (D-15).
- WAL SQLite catalog on the SPEC §10 M0 subset with the full `files` column set (M0-vs-M1 intent labels, R-OQ2), `UNIQUE(drive_id, path)` (R-OQ1), `idx_files_hash`, and the M0 additive `drives` columns `mount_point`/`attached_at` (FR-D3a/B1) + `free_bytes` (FR-D1/B2).
- Single dedicated writer thread (bounded queue, 500-row/5-s batched commits), forward-only `user_version` migrations that refuse a newer catalog, `events.emit()`, and `config.load()` with default+optical health profiles and pipeline params.
- macOS Platform adapter capturing UUID/label/fs/capacity **and free space**, best-effort RO remount (`enforced_by='code-only'` on failure, R-OQ3), SMART returning `unavailable` cleanly when smartctl is absent (D-11/G-13), and `st_birthtime` read; skeletal Linux/Windows adapters present (DD-11).
- RED end-to-end skeleton test (`register→attach→scan→status`) failing for the right reason (unwired commands) — Plan 01-02 turns it GREEN.

## Task Commits

1. **Task 1: uv scaffold + CLI group with --config + pytest harness + failing e2e test (RED)** - `f6d5f28` (feat)
2. **Task 2 (RED): failing catalog unit tests** - `d940149` (test)
3. **Task 2 (GREEN): WAL catalog, single writer, migrations, events, config** - `2601a43` (feat)
4. **Task 3: Platform interface + macOS adapter** - `c1c082f` (feat)

**Plan metadata:** (this docs commit)

## Files Created/Modified

- `pyproject.toml` / `uv.lock` - PEP 621 project, entrypoint, deps, pytest markers (slow/hardware/benchmark), ruff config
- `.gitignore`, `README.md` - repo hygiene + dev quickstart
- `src/diskarchiver/cli.py` - click group with `--config` (ctx.obj) + flat verb stubs (RED)
- `src/diskarchiver/config.py` - baked defaults + TOML overlay
- `src/diskarchiver/events.py` - `emit()` audit row in caller's transaction
- `src/diskarchiver/catalog/schema.sql` - M0 §10 schema + binding/free-space columns
- `src/diskarchiver/catalog/db.py` - WAL connection factory + RO helper
- `src/diskarchiver/catalog/writer.py` - single writer thread + bounded queue
- `src/diskarchiver/catalog/migrations.py` - forward-only user_version migrations
- `src/diskarchiver/platform/{base,macos,linux,windows}.py` - adapter interface + macOS impl + skeletal stubs
- `tests/conftest.py` - cli_runner, synthetic_tree, fake_platform, tmp_catalog fixtures
- `tests/integration/test_skeleton_e2e.py` - RED e2e slice
- `tests/unit/test_catalog.py`, `tests/unit/test_platform.py` - 20 GREEN unit tests

## Decisions Made

- `hw_serial` is best-effort/NULL from `diskutil` volume info; the device hardware serial is resolved via IOKit/smartctl in a later plan (still satisfies FR-D1 capacity+free identity now; column is nullable per §10).
- Omitted the `files.tree_instance_id → tree_instances(id)` FK in M0 because that parent table is not created until Phase 2 (with `foreign_keys=ON`, a FK to a missing table errors). The column exists and stays NULL (R-OQ2 honored).
- `db.connect` uses `check_same_thread=False` so the sole writer thread can own the write connection; the single-writer discipline (RESEARCH Pattern 1), not thread affinity, is what serializes writes.

## Deviations from Plan

None - plan executed exactly as written. Three ruff/lint nits surfaced during verification and were corrected inline before the owning task's commit (datetime.UTC alias, non-blind pytest.raises, and removing the literal `scan_gen` token from schema comments to satisfy the `grep -c scan_gen == 0` acceptance criterion); these are cleanups within planned task scope, not scope changes.

## Issues Encountered

- A transient API 529 (server overload) interrupted execution mid-Task-2 after the RED tests were written but before commit. Resumed per the coordinator's message: confirmed the untracked `tests/unit/` RED set, committed it as the RED commit (`d940149`), then implemented GREEN. The orchestrator's pre-existing edits to `.planning/STATE.md` and `.planning/config.json` were left untouched and never swept into a task commit (all commits used explicit file lists).

## Threat Surface Notes

- No new trust boundaries beyond the plan's `<threat_model>`. T-01-03 (SQL injection) is honored: all catalog SQL is parameterized with `?` (no f-string interpolation of paths/hashes/slugs). T-01-01 (source immutability) groundwork holds — no write-open of any source path exists in the adapter or catalog; the full no-source-write audit lands in Plan 01-06.

## User Setup Required

- `smartctl` (smartmontools) is NOT installed on this host. SMART-at-attach therefore returns tri-state `unavailable` (never "healthy", D-11/G-13); the read-error/latency monitor remains the primary health signal, so the phase is not blocked. Install with `brew install smartmontools` before exercising the FR-D5 SMART path (Plan 01-04). Python 3.13 is provisioned via `uv` (system python is 3.11.6).

## Next Phase Readiness

- Plan 01-02 can now wire the scan pipeline (`os.scandir` walk → blake3 → CatalogWriter) and the four commands against these contracts to turn `tests/integration/test_skeleton_e2e.py` GREEN. Schema, adapter interface, config, and the writer are all in place; `fake_platform` is duck-typed to the real `VolumeIdentity` shape for GREEN wiring.

## Self-Check: PASSED

- All 14 key created files verified present on disk.
- All four task commits verified in `git log`: `f6d5f28`, `d940149`, `2601a43`, `c1c082f`.
- Plan verification: 20 unit tests GREEN; e2e RED (as intended); `PRAGMA journal_mode=wal`, `user_version=1`; `drives` has mount_point/attached_at/free_bytes.

---
*Phase: 01-walking-skeleton*
*Completed: 2026-07-06*
