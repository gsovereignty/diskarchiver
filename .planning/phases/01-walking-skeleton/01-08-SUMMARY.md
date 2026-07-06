---
phase: 01-walking-skeleton
plan: 08
subsystem: scan
tags: [walk, stat, oserror, resume, files.error, fault-tolerance, blake3]

# Dependency graph
requires:
  - phase: 01-walking-skeleton (Plan 01-02/01-06)
    provides: scan.walk / scan.pipeline (walk -> hash -> single writer), catalog-as-checkpoint resume predicate `hash IS NOT NULL OR error IS NOT NULL`
provides:
  - Walk-time metadata-read (stat) failures are recorded as durable files.error rows and never abort the scan (FR-S4)
  - Poison paths become resume skip members, so a partially-failing drive can reach proof-of-completeness (G1/NFR-2)
  - An exception escaping scan_drive leaves the scans row 'interrupted' (resumable), never stranded 'running'
affects: [scan resume, drive retirement proofs, Plan 01-09 writer-death handling]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Metadata-read failures are carried as data on WalkEntry.error (not exceptions), mirroring the existing hash-time OSError path — the walk never raises on a single poison entry"
    - "Defense-in-depth failure surfacing: escaping pipeline exceptions mark the generation resumable ('interrupted') before re-raising as a ClickException"

key-files:
  created:
    - tests/integration/test_read_errors.py (new stat()-time regression test added alongside the existing open-time test)
  modified:
    - src/diskarchiver/scan/walk.py
    - src/diskarchiver/scan/pipeline.py
    - src/diskarchiver/commands/scan.py

key-decisions:
  - "WalkEntry.error is a new final defaulted field (None) so existing positional construction is unaffected; a stat failure yields size=0, mtime/birthtime=None, is_regular preserved"
  - "A walk-time stat failure does NOT feed health_monitor.observe — a stat failure has no meaningful read latency and must not spuriously trip the consecutive-error health halt"
  - "The scans-row interrupted-recovery update runs AFTER writer.close() (nested try/finally) so single-writer discipline is preserved when touching conn"

patterns-established:
  - "Errors-as-data on the walk boundary: an untrusted/failing source dirent produces a recorded entry, never a scan-aborting exception (T-08-01 DoS mitigation)"

requirements-completed: [FR-S4, FR-S1, NFR-2]

# Metrics
duration: ~15min
completed: 2026-07-06
---

# Phase 01 Plan 08: Guard Walk-Time stat() Failures (GAP #1) Summary

**A metadata-read (`stat`) failure on a single source entry is now recorded as a durable `files.error` row and the walk keeps going over the healthy siblings — the poison file becomes a resume skip member instead of aborting the whole scan forever.**

## Performance

- **Duration:** ~15 min
- **Tasks:** 2 completed
- **Files modified:** 3 (+1 test extended)

## Accomplishments

- Closed GAP #1 (BLOCKER): `walk._make_entry` no longer lets an `entry.stat()` `OSError` escape and abort the entire scan. The errno is captured on `WalkEntry.error` and turned into a durable `files.error` row by the pipeline — identical durability to the already-correct hash-time `OSError` path (FR-S4).
- The failing path now satisfies the existing resume predicate (`hash IS NOT NULL OR error IS NOT NULL`), so on the next resume it lands in `skip_paths` and the drive never re-aborts on the identical poison file — restoring the path to proof-of-completeness (G1/NFR-2).
- Added defense-in-depth: any exception still escaping `scan_drive` now marks the `scans` row `status='interrupted'` (a resumable state) with `finished_at`, re-raised as a `click.ClickException`, so an interrupted scan is distinguishable and continuable rather than stranded `running` forever.
- Added a stat()-time regression test proving the alphabetically-first entry's `stat()` `OSError` is recorded while both healthy siblings are still walked and hashed to an independent BLAKE3 recompute.

## Task Commits

Each task was committed atomically:

1. **Task 1: Guard walk-time stat() and carry the error on WalkEntry; consume it in the pipeline** — `06a4f77` (fix)
2. **Task 2: Regression test for stat()-time failure + scan-command resumable failure surface** — `1e38981` (test)

## Files Created/Modified

- `src/diskarchiver/scan/walk.py` — `WalkEntry` gains `error: str | None = None`; `_make_entry` wraps `entry.stat(follow_symlinks=False)` in `try/except OSError`, yielding an error-bearing entry (size=0, mtime/birthtime None, flags incl. FLAG_HIDDEN, is_regular preserved) instead of raising.
- `src/diskarchiver/scan/pipeline.py` — `_handle` initializes `error` from `entry.error`, skips hashing when a walk-time error is present, increments `stats.errors`, and does NOT feed the health monitor a bogus read-latency sample.
- `src/diskarchiver/commands/scan.py` — nested try/finally so the writer is closed before conn is touched; an escaping pipeline exception sets `scans.status='interrupted'` + `finished_at` and re-raises as `ClickException`. Happy-path terminal UPDATE unchanged.
- `tests/integration/test_read_errors.py` — added `test_stat_time_error_records_error_and_siblings_still_walked` (scandir-stub injects a stat()-time OSError on the first entry).

## Deviations from Plan

None — plan executed exactly as written. `commands/scan.py` resume predicate needed no change (confirmed by source read, as the plan anticipated).

## Verification Evidence

- `uv run ruff check` on all edited files — passed.
- `uv run pytest -q tests/integration/test_read_errors.py -x` — 2 passed (existing open-time + new stat()-time).
- `uv run pytest -q tests/unit/test_scan.py tests/integration/test_scan_fixture.py -x` — 10 passed (walk fidelity unchanged).
- `uv run pytest -q -m "not slow and not hardware"` — 88 passed, 4 deselected (no regression).

## Threat Model Coverage

- **T-08-01 (DoS — uncaught stat OSError aborts scan):** mitigated — stat failures captured on `WalkEntry.error`, durable `files.error` row, scan continues, path is a resume skip member.
- **T-08-02 (Tampering — new error path must not write source / escape traversal):** the error path only reads the errno and builds a row; no source-write, symlinks stay unresolved; existing NFR-1 audit test remains green.
- **T-08-04 (Repudiation — failure/interruption must be auditable):** durable per-path `files.error` row; escaping exception marks `scans.status='interrupted'` with a reason.

No new threat surface introduced (no new endpoints, auth paths, or schema changes).

## Self-Check: PASSED

All modified/created files present on disk; all task commits (`06a4f77`, `1e38981`) and the metadata commit (`fa1f257`) verified in git history.
