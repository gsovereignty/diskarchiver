---
phase: 01-walking-skeleton
plan: 06
subsystem: scan-resume
tags: [python, sqlite, resume, kill9, chaos, caffeinate, nfr-1, fr-s3, fr-s4]

# Dependency graph
requires:
  - "01-01: files schema (UNIQUE(drive_id,path), scan_id/first_scan_id, hash, error cols); scans generation table; single-writer CatalogWriter (commit batch = checkpoint)"
  - "01-02: thin scan pipeline (walk -> hash -> writer) with FILE_UPSERT_SQL ON CONFLICT"
  - "01-03: attach binding (drives.mount_point) + scan command target resolution"
  - "01-04: HealthMonitor seam (isolated read errors below threshold never halt)"
  - "01-05: inline signal capture in scan_drive (mime/kind/exif) — extended, not replaced"
provides:
  - "scan.pipeline: catalog-as-checkpoint resume via skip_paths (never re-hash a finished path), files_skipped counter, D-06 TTY/non-TTY progress"
  - "commands.scan: D-14 branch (resume incomplete generation, else open a NEW generation and re-hash fully — no silent no-op, no --rescan flag); caffeinate sleep-inhibit wrap"
  - "Platform.inhibit_sleep(): default no-op context manager; macOS caffeinate -dims -w <pid> guard (NFR-9)"
  - "FR-S4: per-file read errors (errno/message) recorded to files.error without aborting the scan"
  - "NFR-1 PRIMARY control: static write-open audit + runtime source-unchanged probe"
  - "NFR-2/FR-S3 chaos control: kill -9 mid-scan resume with row-count invariance + hash correctness"
affects: [01-07, 02-*]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Catalog-as-checkpoint resume (D-13/D-14): the committed batch IS the checkpoint (no journal). Resume re-walks in the same deterministic byte-lex order and skips paths finished for the current scan_id (hash IS NOT NULL OR error IS NOT NULL), so a kill -9 costs at most one uncommitted batch of rework."
    - "D-14 no-silent-no-op: an incomplete ('running'/'interrupted') generation is CONTINUED; a drive whose last scan is complete opens a NEW scans row and re-hashes fully (genuine re-verification). There is no --rescan flag."
    - "Sleep-inhibit is a Platform capability with a graceful default: base.inhibit_sleep() is a no-op context manager, macOS holds caffeinate -dims -w <pid> so even a kill -9 releases the wake-lock. commands.scan calls it via getattr so any duck-typed adapter degrades to no-op (never a scan blocker)."
    - "NFR-1 is proven two ways: a static audit (no write/append open exists in src/diskarchiver — the tool persists only via sqlite3) and a runtime probe (a full scan leaves the source tree byte-for-byte unchanged: file set, sizes, mtimes, sha256)."
    - "Chaos subprocess uses a slowed hash (real BLAKE3 + tiny per-file sleep) to widen the kill window deterministically; the parent polls the WAL catalog and kills once a batch has committed but before the walk finishes."

key-files:
  created:
    - tests/integration/test_read_errors.py
    - tests/chaos/__init__.py
    - tests/chaos/test_kill9_resume.py
    - tests/unit/test_no_source_write.py
  modified:
    - src/diskarchiver/scan/pipeline.py
    - src/diskarchiver/commands/scan.py
    - src/diskarchiver/platform/macos.py
    - src/diskarchiver/platform/base.py
    - tests/conftest.py

key-decisions:
  - "Resume skips on (hash IS NOT NULL OR error IS NOT NULL) for the current scan_id (R-OQ1): a recorded read error is a *finished* observation for the generation, not a retry, so it is skipped on resume (it remains auditable and blocks retirement until waived, FR-S4)."
  - "The D-14 generation decision lives in commands.scan (it owns the scans row + read connection); the skip set is queried before the writer thread starts and passed into scan_drive as skip_paths. The pipeline stays a pure producer with no read connection (single-writer discipline intact)."
  - "commands.scan calls platform.inhibit_sleep() via getattr(...) so the pre-existing duck-typed fake platforms in the health/prefail tests (which never declared the method) keep working without edits, while real/base adapters provide it."

requirements-completed: [FR-S3, FR-S4, NFR-1, NFR-2, NFR-9]

# Metrics
duration: ~25min
completed: 2026-07-06
---

# Phase 1 Plan 06: Resumable Scan + Read-Error Capture + No-Source-Write Audit Summary

**The resume-critical slice: the scan is now crash-safe and resumable via catalog-as-checkpoint (a `kill -9` at any point relaunches into the SAME generation, skips already-finished paths, and produces zero duplicate rows with correct hashes), records per-file read errors without ever aborting the scan (FR-S4), reports progress on TTY and non-TTY (D-06), and holds a `caffeinate` wake-lock for weeks-long unattended runs (NFR-9) — all guarded by the PRIMARY NFR-1 controls that prove no code path ever writes to a source.**

## Performance

- **Duration:** ~25 min
- **Completed:** 2026-07-06
- **Tasks:** 2
- **Files:** 4 created, 5 modified

## Accomplishments

- **Resumable batched pipeline (Task 1).** `scan_drive` gained a `skip_paths` set: a regular file whose NFC path is already finished for the current generation is re-walked (order stays deterministic byte-lex) but never re-hashed, and a `files_skipped` counter records the saved work. `commands.scan` implements the D-14 branch — an incomplete (`running`/`interrupted`) generation is CONTINUED (its scan_id reused, its finished paths queried into the skip set before the writer starts), while a drive whose last scan is `complete` opens a NEW `scans` row and re-hashes fully (no silent no-op, no `--rescan` flag). Verified manually: a second scan on a completed 2-file drive produced a second `scans` row (both `complete`) with the `files` count unchanged at 2 (idempotent `ON CONFLICT`).
- **Per-file read-error capture (Task 1, FR-S4).** An `OSError` during a file's hash is recorded to `files.error` (`errno=<n>: <message>`) with `hash` left NULL; the scan continues over the remaining files. An isolated error is not a health fault (that is the consecutive-error threshold, Plan 01-04). Verified by `tests/integration/test_read_errors.py`: a `chmod 000` file lands a durable `files.error` carrying an errno while all four readable siblings hash correctly and the scan does not halt.
- **D-06 progress + NFR-9 caffeinate (Task 1).** `scan_drive` renders a `click.progressbar` when stdout is a TTY, else emits a periodic per-drive summary line (files/bytes/MiB-s/errors/skipped) every `progress_interval_s`. `Platform.inhibit_sleep()` is a new capability: a no-op context manager by default, overridden on macOS to hold `caffeinate -dims -w <pid>` for the scan's duration (tied to the process so a `kill -9` releases the wake-lock, completion-notification deferred per R-OQ4). `commands.scan` wraps the scan in it via `getattr` so any adapter degrades to no-op.
- **kill -9 chaos resume (Task 2, FR-S3/NFR-2).** `tests/chaos/test_kill9_resume.py` (marked `slow`) launches a real `scan` subprocess against a 120-file tree with small commit batches, polls the WAL catalog, `kill -9`s it once a batch has committed mid-scan, then relaunches. It asserts the interrupted generation auto-resumes (a single `scans` row reaching `complete` — at most one uncommitted batch redone), the final row count equals 120 with ZERO duplicate `(drive_id, path)` rows, and every stored hash matches an independent BLAKE3 recompute. Stable across repeated runs.
- **NFR-1 PRIMARY control (Task 2).** `tests/unit/test_no_source_write.py` proves the no-source-write guarantee two ways: a static audit failing on any write/append/exclusive `open(...)` (or `.write_text`/`.write_bytes`) anywhere in `src/diskarchiver/` (the tool persists only via `sqlite3`; the audit excludes `subprocess.Popen(` and method-style `.open()`), and a runtime probe running a full scan over a fixture tree and asserting it is byte-for-byte unchanged afterwards (file set, sizes, mtimes, sha256).
- **Verification.** Fast suite `uv run pytest -m "not slow and not hardware"` = **79 passed** (was 76: +1 read-errors, +2 no-source-write; chaos deselected). Chaos `uv run pytest -m slow tests/chaos/test_kill9_resume.py` = green (3/3 repeat runs). `ruff check src tests` clean. `grep -REc "open\([^,]*, *['\"][wa]" src/diskarchiver/` returns no write-mode opens.

## Task Commits

1. **Task 1 — resumable pipeline, read-error capture, progress, caffeinate wrap** — `3fd152b` (feat)
2. **Task 2 — kill -9 chaos resume + NFR-1 no-source-write audit** — `8d919b8` (test)

**Plan metadata:** (this docs commit)

## Files Created/Modified

- `src/diskarchiver/scan/pipeline.py` — `skip_paths` resume + `files_skipped`; refactored per-entry handling into `_handle`; D-06 TTY/non-TTY progress; read-error capture retained
- `src/diskarchiver/commands/scan.py` — D-14 resume-vs-new-generation branch; skip-set query before writer start; `inhibit_sleep` wrap via `getattr`; resume-aware output line
- `src/diskarchiver/platform/macos.py` — `inhibit_sleep()` holding `caffeinate -dims -w <pid>`, graceful when caffeinate is absent
- `src/diskarchiver/platform/base.py` — `Platform.inhibit_sleep()` default no-op context manager
- `tests/conftest.py` — `fake_platform` gains `inhibit_sleep` (no-op) so command-level tests satisfy the new capability
- `tests/integration/test_read_errors.py` — unreadable file records errno + scan completes (FR-S4)
- `tests/chaos/__init__.py`, `tests/chaos/test_kill9_resume.py` — kill -9 mid-scan resume invariants (FR-S3/NFR-2)
- `tests/unit/test_no_source_write.py` — static write-open audit + runtime source-unchanged probe (NFR-1)

## Decisions Made

- **A recorded read error is a finished observation.** Resume skips on `hash IS NOT NULL OR error IS NOT NULL` (R-OQ1), so a file that errored is not retried on resume — it stays auditable in `files.error` and blocks retirement until waived (FR-S4), rather than being re-read every relaunch.
- **The generation decision lives in the command, the skip in the pipeline.** `commands.scan` owns the `scans` row and the read connection, so it decides resume-vs-new and queries the finished-path set before the writer thread starts; `scan_drive` remains a pure producer with no read connection (single-writer discipline preserved).
- **`inhibit_sleep` via `getattr` for duck-typed compatibility.** The pre-existing prefail test builds a minimal `SimpleNamespace` platform; calling the method defensively keeps that (and any future adapter) working while real adapters provide the real wake-lock.

## Deviations from Plan

### Auto-fixed / necessary adjustments

**1. [Rule 2 — Missing critical functionality] Added `Platform.inhibit_sleep` default to base.py.**
- **Found during:** Task 1 (the caffeinate wrap needed a Platform capability).
- **Issue:** `platform/base.py` was not in the plan's `files_modified`, but the sleep-inhibit wrap (R-OQ4/NFR-9) must live behind the `Platform` interface (DD-11); Linux/Windows and duck-typed adapters need a graceful default.
- **Fix:** Added a concrete (non-abstract) `inhibit_sleep()` returning `contextlib.nullcontext()` on the base; macOS overrides it. No adapter breaks.
- **Files modified:** `src/diskarchiver/platform/base.py`
- **Commit:** `3fd152b`

**2. [Rule 3 — Blocking] `fake_platform` fixture needed `inhibit_sleep`.**
- **Found during:** Task 1 verification (command-level tests drive `scan` with the fake platform).
- **Issue:** `commands.scan` now calls `platform.inhibit_sleep()`; the `fake_platform` fixture (used by the e2e + health tests) did not declare it. `conftest.py` was not in `files_modified`.
- **Fix:** Added `inhibit_sleep=lambda: contextlib.nullcontext()` to `fake_platform`; and made `commands.scan` call it via `getattr` so the health/prefail test's ad-hoc `SimpleNamespace` platform (which cannot be edited from this plan cleanly) also degrades to no-op.
- **Files modified:** `tests/conftest.py`, `src/diskarchiver/commands/scan.py`
- **Commit:** `3fd152b`

## Authentication Gates

None.

## Threat Surface Notes

All plan `<threat_model>` mitigations are implemented and tested:
- **T-06-01 (writing to a source — NFR-1):** PRIMARY control `tests/unit/test_no_source_write.py` — static write-open audit + runtime byte-for-byte source-unchanged probe. No apply/write path exists in M0.
- **T-06-02 (torn resume / duplicate rows on kill -9 — NFR-2):** row written only after full hash+size; idempotent `ON CONFLICT(drive_id,path) DO UPDATE`; commit batch = checkpoint; `tests/chaos/test_kill9_resume.py` asserts row-count invariance + hash correctness + single-generation resume.
- **T-06-03 (huge/sparse/fifo/device-node DoS):** unchanged from Plan 01-05 — only regular files are hashed; fifos/sockets/device nodes skipped in the walk; bounded buffers.
- **T-06-04 (read-error repudiation):** per-file `files.error` with errno; `scans.status` transitions (`running`→`complete`/`halted-health`) recorded; errors remain durable across resume.

No new trust boundaries or security surface beyond the plan's register.

## Known Stubs

None. The `caffeinate` wake-lock runs only on macOS with `caffeinate` present (degrades to no-op otherwise, by design — sleep prevention is best-effort and never a scan blocker, R-OQ4). Completion-notification is deferred per R-OQ4. Real-hardware validation of resume across an actual USB unplug (vs. the deterministic `kill -9` subprocess) remains the in-phase manual gate per 01-VALIDATION.md.

## Next Phase Readiness

- Plan 01-07 (phase gate / proof) builds on a scan that is now interruption-tolerant end to end (NFR-2) and provably read-only (NFR-1).
- The resume machinery (skip-finished-paths, single-generation continuation) is the foundation for the M1 rescan/sighting semantics (§10.2) and the completeness-with-proof manifest (G1).

## Self-Check: PASSED

- All 4 created + 5 modified files verified present on disk.
- Both task commits verified in `git log`: `3fd152b`, `8d919b8`.
- Plan verification: 79 fast tests pass (`-m "not slow and not hardware"`); chaos green under `-m slow`; ruff clean; acceptance greps satisfied (`ON CONFLICT` + `hash IS NOT NULL|scan_id` in pipeline.py, `caffeinate` in macos.py, zero write-mode opens in src); D-14 complete→new-generation branch manually confirmed (2 scans rows, files count stable at 2).
- Artifact minimums met: pipeline.py (274≥60), test_kill9_resume.py (188≥30), test_no_source_write.py (118≥20).

---
*Phase: 01-walking-skeleton*
*Completed: 2026-07-06*
