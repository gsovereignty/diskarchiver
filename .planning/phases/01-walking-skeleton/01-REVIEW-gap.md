---
phase: 01-walking-skeleton
reviewed: 2026-07-06T14:48:58Z
depth: standard
files_reviewed: 4
files_reviewed_list:
  - src/diskarchiver/commands/scan.py
  - src/diskarchiver/scan/walk.py
  - tests/integration/test_resume_error_tally.py
  - tests/integration/test_read_errors.py
findings:
  critical: 0
  warning: 1
  info: 2
  total: 3
status: issues_found
---

# Phase 01: Code Review Report (gap-closure 01-11)

**Reviewed:** 2026-07-06T14:48:58Z
**Depth:** standard
**Files Reviewed:** 4
**Status:** issues_found

## Summary

Scope: the diff since `75fb5bf` for gap-closure plan 01-11, which fixed WR-02
(`scan.py` — derive `scans.errors`/`files_seen`/`bytes_hashed` from a single
committed-truth aggregate over the `files` table) and WR-03 (`walk.py` — the two
directory-level `OSError` paths now yield error-bearing `WalkEntry` rows instead
of silently returning/continuing).

**Both fixes are correct.** I verified:

- **SQL correctness.** The `FILTER (WHERE ...)` aggregate is valid on the runtime
  SQLite (3.42; `FILTER` requires ≥3.30) and computes the intended per-generation
  totals. `COALESCE(SUM(size) FILTER (WHERE hash IS NOT NULL), 0)` guards the
  all-NULL case; `COUNT(*)` and `COUNT(*) FILTER (WHERE error IS NOT NULL)` never
  return NULL. Tuple-unpacking of the three-column row is correct.
- **Committed-truth timing.** The aggregate SELECT runs on the main thread only
  *after* `writer.close()` drains the queue, performs its final `_flush()` +
  `commit()`, and joins the writer thread — so every batch is committed before
  the query and the single-writer discipline is preserved (main thread never
  touches `conn` while the writer owns it). This holds on the normal, halted, and
  resumed paths.
- **Resume/skip semantics.** On a resumed generation the `scan_id` is reused;
  skip-path rows retain that `scan_id`, and new rows are upserted with the same
  `scan_id`, so `COUNT(*) WHERE scan_id=?` correctly equals the whole
  generation's row count (test asserts `files_seen == 5`, `errors == 1` against
  the undercounted in-memory `stats.errors == 0`). `stats.files_skipped` is
  correctly retained as a this-run diagnostic in the summary line.
- **WalkEntry construction.** Both new error entries set `is_regular=False`,
  `size=0`, NULL time fields, correct `FLAG_HIDDEN` derivation, and a durable
  `error` string carrying `errno` + the `(directory unreadable)` marker the tests
  assert on. The pipeline's `entry.error is not None` branch records them as
  `files.error` rows without feeding the health monitor and without descending.
- **No source writes / no escape.** Neither new path opens or descends the
  source; the stat-failure path correctly declines to descend (no inode key ⇒ no
  loop/escape guard), leaving Pitfall-5 guards intact (NFR-1 preserved).
- **Tests.** All 5 tests in the two integration files pass (`0.07s`).

No BLOCKER-severity defects were found. One robustness WARNING and two INFO items
follow.

## Warnings

### WR-01: An unreadable scan *root* produces a `files` row with an empty path

**File:** `src/diskarchiver/scan/walk.py:119` (reached from `walk()` at line 91 →
`_walk_dir(abs_root, "", ...)`)
**Issue:** The new `os.scandir` `OSError` branch derives the entry path from
`rel_prefix`. For every *nested* unreadable directory this is the correct
relative path, but when the scan **root itself** is unreadable, `_walk_dir` is
first invoked with `rel_prefix=""`. `_relpath_nfc("")` returns `("", None)`, so
the yielded `WalkEntry.path` is the empty string, which the pipeline persists as a
`files` row with `path=''`. This is strictly better than the pre-fix behavior (a
silent `return` that reported the scan `complete` over zero files — the exact G1
hole WR-03 targets), and it does not crash (`path TEXT NOT NULL` is satisfied by
`''`; `UNIQUE(drive_id, path)` tolerates one empty-path row). But an empty-path
row representing the volume root as a "file" is a degenerate record that
downstream G1 accounting / reconciliation may not anticipate, and there is no test
covering a root-unreadable scan.
**Fix:** Give the root case an explicit, non-empty sentinel path so the error row
is unambiguous, e.g. in the `os.scandir` `except` branch:
```python
rel_for_path = rel_prefix or "."   # root of the volume
nfc, path_raw = _relpath_nfc(rel_for_path)
```
and add an integration test that points `scan` at a chmod-000 root and asserts a
single durable error row with a meaningful path plus `errors == 1`,
`status == 'complete'`.

## Info

### IN-01: "files seen before halt" now reports the whole-generation count on a resumed+halted scan

**File:** `src/diskarchiver/commands/scan.py:270` (and the `health-halt` event at
line 244)
**Issue:** `files_seen` is now the committed count for the entire generation
(`COUNT(*) WHERE scan_id=?`). On a scan that *resumes* an interrupted generation
and then health-halts, this cumulative figure includes prior-run skipped rows, so
the operator message `"{files_seen} files seen before halt"` can exceed what this
run actually observed before halting. The number is arguably *more* correct
(generation truth), but the "before halt" wording implies a this-run tally.
**Fix:** Reword to reflect generation truth, e.g. `"{files_seen} files recorded
for this generation, {errors} errors"`, or keep the in-memory `stats.files_seen`
solely for the halt liveness message while continuing to persist committed truth
to the `scans` row and events.

### IN-02: Directory `stat`-failure error text says "directory unreadable" though the failure was a metadata read

**File:** `src/diskarchiver/scan/walk.py:169`
**Issue:** The second directory-level `OSError` path (`entry.stat()` failing on a
directory dirent) reuses the `(directory unreadable)` marker, but the failure is a
`stat`/metadata-read error, not a listing/permission failure on the directory
contents. Both dir paths sharing the marker is convenient for the test assertion,
but the message can mislead an operator diagnosing the errno.
**Fix:** Use a distinct marker for the two cases, e.g. `(directory stat failed)`
vs `(directory unreadable)`, and update the corresponding assertion in
`test_stat_failing_directory_records_error`.

---

_Reviewed: 2026-07-06T14:48:58Z_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_
