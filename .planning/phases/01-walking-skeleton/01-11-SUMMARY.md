---
phase: 01-walking-skeleton
plan: 11
subsystem: scan-command / walk
tags: [g1, completeness, resume, fr-s4, fr-r1, nfr-2, gap-closure, code-review]
requires: [01-08, 01-09]
provides:
  - "terminal completeness tallies (bytes_hashed, files_seen, errors) all derived from committed truth for the generation via one query, used consistently across the scans row, both audit events, and the operator summary (WR-02)"
  - "durable files.error rows for BOTH directory-level OSError paths in the walk (os.scandir EACCES and directory-stat failure), each carrying errno + 'directory unreadable' (WR-03)"
affects:
  - src/diskarchiver/commands/scan.py
  - src/diskarchiver/scan/walk.py
tech-stack:
  added: []
  patterns:
    - "committed-truth SELECT ... FILTER (WHERE ...) aggregate as the single source of truth for terminal tallies (SQLite >=3.30, Python 3.13 ships >=3.40)"
    - "error-bearing WalkEntry (is_regular=False, size=0, error set) flows through the pipeline's existing `if entry.error is not None` branch — no pipeline change"
key-files:
  created:
    - tests/integration/test_resume_error_tally.py
  modified:
    - src/diskarchiver/commands/scan.py
    - src/diskarchiver/scan/walk.py
    - tests/integration/test_read_errors.py
decisions:
  - "WR-02: errors and files_seen (alongside the pre-existing bytes_hashed) are all derived from ONE committed-truth query over `files WHERE drive_id=? AND scan_id=?` using aggregate FILTER clauses, and used at every terminal report site (scans UPDATE, scan event, health-halt event, both summary strings). stats.files_skipped is deliberately kept from stats — it is a this-run resume diagnostic, not a completeness tally."
  - "WR-03: the directory error row IS a `skip_paths` member (satisfies `hash IS NOT NULL OR error IS NOT NULL`), but because the pipeline resume fast-path keys on `is_regular`, a still-unreadable directory is re-walked and idempotently re-recorded (fresh errno) on resume rather than skipped — intended, since there is no hashing rework to avoid and re-affirming a persistent unreadable subtree is correct. The resume predicate was NOT broadened (kill-9 resume SC3 untouched)."
  - "pipeline.py left unchanged: its `if entry.error is not None` branch already writes any error-bearing entry as a durable files.error row without hashing and without feeding the health monitor — exactly what a directory-error entry needs."
metrics:
  duration: ~12 min
  completed: 2026-07-06
  tasks: 2
  files: 4
---

# Phase 01 Plan 11: Close WR-02 / WR-03 Completeness Findings Summary

Closes two 01-REVIEW.md completeness findings that let the G1 machine-checkable proof (the `files` table plus the `scans` summary) disagree with, or silently omit, the true state of a partially-failing drive: WR-02 (resume-undercount of `scans.errors`/`files_seen`) and WR-03 (unreadable directories vanishing with no durable record).

## What Was Built

### Task 1 — WR-02: committed-truth terminal tallies (`commands/scan.py`)
- Replaced the single-column committed-truth `bytes_hashed` SELECT with ONE query deriving all three terminal tallies for the generation:
  `SELECT COALESCE(SUM(size) FILTER (WHERE hash IS NOT NULL), 0), COUNT(*), COUNT(*) FILTER (WHERE error IS NOT NULL) FROM files WHERE drive_id=? AND scan_id=?` → locals `bytes_hashed, files_seen, errors`.
- Used those committed-truth locals CONSISTENTLY in place of `stats.files_seen`/`stats.errors` at every terminal report site: the `UPDATE scans` row, the `scan` audit event, the `health-halt` audit event, and BOTH operator return strings. The scans row, audit log, and summary are now a single source of truth that agrees with the `files` table after a resume.
- Kept `stats.files_skipped` from `stats` in the summary line (a genuine this-run "N already-done skipped" resume diagnostic) and left `stats.halted`/`stats.halt_reason`/`monitor.profile_name` unchanged. Extended the terminal comment to state all three tallies come from committed truth (mirroring 01-09's rationale).
- `tests/integration/test_resume_error_tally.py` (new): a two-generation, fully in-process resume (no subprocess/kill). Generation 1 scans a tree with 4 readable files + 1 chmod-000 file → `scans.errors == 1`. The scan row is forced back to `status='running'`; generation 2 RESUMES the same `scan_id`, skipping the error file (a `skip_paths` member) BEFORE any this-run error increment. Asserts the fix: `scans.errors == 1` (NOT the undercounted 0) and equals `COUNT(*) files WHERE error IS NOT NULL`; `scans.files_seen == COUNT(*) files` (== 5); and the latest `scan` event's `detail.errors == 1`. The chmod bit is restored in a `finally`.

### Task 2 — WR-03: durable directory-error rows (`scan/walk.py`)
- Fixed BOTH silent directory-level `OSError` paths in `_walk_dir`:
  1. The `os.scandir(abs_dir)` guard: `except OSError as exc:` now yields a `WalkEntry` for the directory itself (`abs_path=abs_dir`, path from `_relpath_nfc(rel_prefix)`, size=0, mtime/birthtime=None, `is_regular=False`, `FLAG_HIDDEN` on a dot-name, `error="errno=…: … (directory unreadable)"`) before returning.
  2. The directory-descent `entry.stat(follow_symlinks=False)` guard: `except OSError as exc:` now yields the analogous error `WalkEntry` (path from `_relpath_nfc(rel)`) before continuing — never descending (no inode key for the loop guard) and never resolving/traversing the directory.
- `pipeline.py` was NOT modified: its existing `if entry.error is not None` branch writes any error-bearing entry as a durable `files.error` row without hashing and without feeding the health monitor.
- `tests/integration/test_read_errors.py` (modified): added two directory-level regression tests alongside the two pre-existing file-level tests. `test_unreadable_directory_records_error_and_siblings_still_walked` uses a real chmod-000 subdirectory (scandir EACCES) and asserts a durable `files.error` row (hash NULL, errno + 'directory unreadable'), both healthy siblings hashed to an independent BLAKE3 recompute, no halt, and the directory path as a resume skip member. `test_stat_failing_directory_records_error` injects a stat-failing directory dirent via a `walk_mod.os.scandir` stub and asserts the same durable-error / no-abort / siblings-hashed outcome.

## Verification

- `uv run pytest -q tests/integration/test_resume_error_tally.py -x` → 1 passed
- `uv run pytest -q tests/integration/test_read_errors.py -x` → 4 passed (2 file-level + 2 new directory-level)
- `uv run pytest -q -m "not slow and not hardware"` → 98 passed, 4 deselected (no regression)
- `uv run pytest -q -m slow` → 1 passed (kill-9 resume unaffected — resume predicate untouched, SC3 held)
- `uv run ruff check` → clean (all edited/created files, whole tree)
- Source read confirms: committed-truth `errors`/`files_seen`/`bytes_hashed` used at every terminal report site in scan.py; both directory OSError paths in walk.py yield an error-bearing `WalkEntry` with 'directory unreadable'; `pipeline.py` unchanged.

## Threat Model Coverage

- **T-11-01 (Repudiation/Integrity — resume-undercount of scans.errors/files_seen)** — mitigated: all three terminal tallies derived from committed truth over the generation's `files` rows and used as a single source of truth in the scans row, both audit events, and the operator summary.
- **T-11-02 (Repudiation/Denial of coverage — unreadable-directory subtree vanishes)** — mitigated: both directory OSError paths emit a durable error `WalkEntry` (errno + 'directory unreadable'); the pipeline writes a `files.error` row so the subtree is machine-checkable, auditable, and a resume/reconciliation member.
- **T-11-03 (Tampering — new directory-error path must not write/descend the source)** — held: the error path only reads the errno and builds a row (no write-open, no descent, no realpath-follow); symlink/volume-containment guards unchanged; the NFR-1 static write-open audit remains green.
- **T-11-04 (Spoofing/Traversal — stat-failing directory could be a race/adversarial dirent)** — accepted: `is_dir(follow_symlinks=False)`/`is_symlink()` gating unchanged; a stat failure yields a RECORDED, NON-descended entry; byte-lex ordering preserved. No new traversal surface.

## Deviations from Plan

None — plan executed exactly as written. `pipeline.py` was confirmed to need no change (as the plan anticipated), and the SQLite aggregate `FILTER` form was available (Python 3.13's bundled SQLite), so the documented three-statement fallback was not required.

## Known Stubs

None.

## Self-Check: PASSED
- FOUND: src/diskarchiver/commands/scan.py (281 lines; committed-truth SELECT with `error IS NOT NULL` at the terminal block)
- FOUND: src/diskarchiver/scan/walk.py (245 lines; 'directory unreadable' on both OSError paths, lines 130 and 169)
- FOUND: tests/integration/test_read_errors.py (376 lines; 4 tests)
- FOUND: tests/integration/test_resume_error_tally.py (151 lines)
- FOUND commit bc22dca (Task 1 — WR-02)
- FOUND commit c7f2eeb (Task 2 — WR-03)
