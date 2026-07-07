---
phase: 02-disposition-ingest-dedup-m1
plan: 11
subsystem: infra
tags: [sqlite, backup-api, vacuum-into, atomic-rename, crash-safety, snapshot, wal]

# Dependency graph
requires:
  - phase: 02-01
    provides: "migration 002 (M1 tables) so snapshot copies a complete catalog"
  - phase: 02-03
    provides: "multi-drive/scale fixtures + cas_dest destination harness"
  - phase: 01 (M0)
    provides: "catalog/db.py connect_readonly(), events.emit dual-write, config.catalog_path, commands/scan.py lifecycle"
provides:
  - "snapshot.snapshot_catalog() — crash-safe live-WAL catalog snapshot (backup()→LOCAL temp→integrity_check→atomic-rename→rotate; VACUUM INTO fallback)"
  - "commands/snapshot.py run() — manual `snapshot` verb (FR-R4 event dual-write)"
  - "reusable snapshot_catalog(..., trigger='drive-ingested', conn=conn) entry point for 02-13 to wire on drive advance to `ingested` (D2-21)"
  - "SnapshotError typed exception (block-on-HIGH: never publishes an unverified copy)"
affects: [02-13 (ingest wires the drive-ingested auto-trigger call site)]

# Tech tracking
tech-stack:
  added: []  # stdlib only — sqlite3/shutil/os/tempfile/uuid (zero new packages, T-02-11-SC accept)
  patterns:
    - "verify-before-publish: integrity_check on the LOCAL temp gates any destination write"
    - "publish-then-prune rotation that never drops the last-known-good"
    - "uuid dest-temp + fsync + os.replace atomic publish (FR-I4 same-FS rename)"

key-files:
  created:
    - src/diskarchiver/snapshot.py
    - tests/unit/test_snapshot.py
    - tests/chaos/test_kill9_snapshot.py
  modified:
    - src/diskarchiver/commands/snapshot.py  # filled the 02-02 stub
    - tests/unit/test_cli_verbs.py           # dropped snapshot from the not-implemented stub list

key-decisions:
  - "backup() is primary (byte-faithful, restartable, pages=1000/sleep=0.05); VACUUM INTO is the starvation fallback (Q-31/RESEARCH A2)"
  - "Two published artifacts per snapshot: a timestamped catalog.<utc>.sqlite (rotated) + a stable catalog.sqlite pointer, both via atomic os.replace"
  - "Microsecond-resolution, lexically-sortable UTC stamp so rapid successive snapshots never collide and rotation ordering matches chronology"
  - "DEFAULT_KEEP=7; keep floored at 1 and newest is never a prune candidate (never-drop-last-good)"
  - "run(config_path, dest, keep) takes the destination as the runtime positional arg (DD-9/NFR-10), NOT a config key"

patterns-established:
  - "Crash-safe destination publish: build+verify locally, cross the boundary only with a finished file, replace atomically, prune only after (G-15/NFR-5)"
  - "Standalone-degradable audit: events.emit only when a live conn is passed; the no-conn runner still publishes safely"

requirements-completed: [FR-I6, NFR-5]

# Metrics
duration: ~30min
completed: 2026-07-07
---

# Phase 2 Plan 11: Crash-Safe Catalog Snapshot Summary

**`snapshot_catalog()` copies the live-WAL catalog via `Connection.backup()` into a LOCAL temp, gates it on `PRAGMA integrity_check`, then atomically `os.replace`-publishes to the destination with publish-then-prune rotation that can never drop the last-known-good — proven un-tearable by a kill -9 chaos test.**

## Performance

- **Duration:** ~30 min
- **Completed:** 2026-07-07
- **Tasks:** 3
- **Files modified:** 5 (2 created source, 2 created tests, 1 stub filled, 1 test list trimmed)

## Accomplishments
- `snapshot.py`: `snapshot_catalog()` runs `Connection.backup(pages=1000, sleep=0.05)` from a dedicated `connect_readonly` connection into a LOCAL temp beside the catalog (never the destination FS, G-15), verifies `integrity_check == "ok"` + a representative `SELECT count(*) FROM files` BEFORE any destination write, then `shutil.copyfile`→`os.fsync`→`os.replace` publishes a timestamped snapshot and refreshes the stable `catalog.sqlite` pointer.
- Rotation keeps N (default 7), prunes strictly AFTER the new verified copy is durably renamed, and never selects the newest (last-known-good) as a prune candidate even when `keep=0`.
- `VACUUM INTO` fallback triggers on forced `use_vacuum=True` or when `backup()` raises `sqlite3.OperationalError` from hot-writer starvation (RESEARCH A2).
- `commands/snapshot.py`: manual `snapshot` verb mirroring the scan.py lifecycle, validating the runtime `dest` directory and dual-writing an FR-R4 `snapshot` event; `SnapshotError` surfaces as a clean `ClickException`.
- Reusable `trigger="drive-ingested"` entry point proven to publish + emit the auto-trigger event — 02-13 wires the `commands/ingest.py` call site.
- Kill -9 chaos test: a slowed destination-copy subprocess killed at a randomized pre-rename point never yields a torn canonical file; every published snapshot passes `integrity_check`; the prior good snapshot survives byte-intact.

## Task Commits

1. **Task 1: snapshot_catalog() core** — `f4a9bd7` (feat)
2. **Task 2: snapshot command + drive-ingested trigger** — `98d258a` (feat)
3. **Task 3: kill -9 chaos test** — `c2c26b8` (test)

**Deviation commit:** `4011332` (test: drop snapshot from the not-implemented stub list)

## Files Created/Modified
- `src/diskarchiver/snapshot.py` — crash-safe snapshot pipeline + `SnapshotError` + rotation
- `src/diskarchiver/commands/snapshot.py` — filled the 02-02 `run()` stub (manual verb)
- `tests/unit/test_snapshot.py` — 15 tests: verify-before-publish, atomic publish, integrity gate, rotation (keep-N / publish-before-prune / never-drop-last-good), VACUUM fallback (forced + starvation), FR-R4 events, command, drive-ingested trigger
- `tests/chaos/test_kill9_snapshot.py` — kill -9 mid-copy chaos control (`pytest.mark.slow`)
- `tests/unit/test_cli_verbs.py` — removed `snapshot` from the stub parametrize list (now implemented)

## Decisions Made
- Chose the Online Backup API as the primary mechanism with `VACUUM INTO` as the starvation fallback (Q-31 discretion, RESEARCH A2 — both pre-vetted).
- Publish two atomic artifacts (timestamped + stable pointer) so callers get both a rotating history and a stable `catalog.sqlite` filename.
- Second positional CLI arg is the destination directory (the 02-02 delegator passes it through positionally); no `cli.py` change was needed and none was made.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] Stale stub-surface assertion after filling the snapshot verb**
- **Found during:** Post-task verification (regression scan)
- **Issue:** `tests/unit/test_cli_verbs.py` asserted the `snapshot` verb still reports "not yet implemented"; filling its `run()` body (this plan's core deliverable) made that assertion fail.
- **Fix:** Removed `snapshot` from the not-implemented parametrize list and added an explanatory NOTE — mirroring the identical precedent 02-08 established in this same file when it filled `preflight-dest`. `snapshot` remains asserted in the `--help` surface test.
- **Files modified:** tests/unit/test_cli_verbs.py
- **Verification:** `uv run pytest tests/unit/test_cli_verbs.py -q` → 9 passed
- **Committed in:** 4011332

---

**Total deviations:** 1 auto-fixed (1 bug/stale-test). No `cli.py` or `commands/ingest.py` modifications (file ownership preserved for 02-02 / 02-13).
**Impact on plan:** Necessary to keep the verb-surface test truthful after the planned implementation. No scope creep.

## Issues Encountered
- `sqlite3.Connection.backup` is an immutable-type method and cannot be monkeypatched directly; the starvation-fallback test instead wraps the read connection returned by `connect_readonly` so `backup()` raises `OperationalError` while `execute()` (VACUUM INTO) delegates to the real connection — exercising the true fallback path.
- Parallel-wave note: this plan executed on a shared branch alongside 02-09/02-10/02-14. A pre-existing `test_no_source_write.py` failure flags `src/diskarchiver/cas/store.py:155` (owned by the CAS plans, not 02-11); this plan's `snapshot.py` is explicitly NOT flagged. Logged to `deferred-items.md`. A transient `dedup.reports` import error resolved once 02-14 landed.

## User Setup Required
None - no external service configuration required.

## Next Phase Readiness
- `snapshot_catalog(catalog_path, dest_dir, *, keep, trigger, conn, use_vacuum)` is the stable entry point 02-13 will call with `trigger="drive-ingested", conn=conn` when a drive advances to `ingested` (D2-21). The callable and its event contract are proven here; 02-13 owns only the call site inside `commands/ingest.py`.

## Self-Check: PASSED

- All created files present: `snapshot.py`, `commands/snapshot.py`, `test_snapshot.py`, `test_kill9_snapshot.py`.
- All task commits present: `f4a9bd7`, `98d258a`, `c2c26b8`, `4011332`.
- Verify gates green: `test_snapshot.py` (15 passed), `test_kill9_snapshot.py` (passed, 5× stable), `ruff check` clean.

---
*Phase: 02-disposition-ingest-dedup-m1*
*Completed: 2026-07-07*
