---
phase: 01-walking-skeleton
reviewed: 2026-07-06T11:32:14Z
depth: standard
files_reviewed: 19
files_reviewed_list:
  - src/diskarchiver/catalog/db.py
  - src/diskarchiver/catalog/migrations.py
  - src/diskarchiver/catalog/schema.sql
  - src/diskarchiver/catalog/writer.py
  - src/diskarchiver/cli.py
  - src/diskarchiver/commands/attach.py
  - src/diskarchiver/commands/register.py
  - src/diskarchiver/commands/scan.py
  - src/diskarchiver/commands/status.py
  - src/diskarchiver/config.py
  - src/diskarchiver/events.py
  - src/diskarchiver/identity.py
  - src/diskarchiver/platform/base.py
  - src/diskarchiver/platform/macos.py
  - src/diskarchiver/scan/hasher.py
  - src/diskarchiver/scan/health.py
  - src/diskarchiver/scan/pipeline.py
  - src/diskarchiver/scan/signals.py
  - src/diskarchiver/scan/walk.py
findings:
  critical: 2
  warning: 5
  info: 0
  total: 7
status: issues_found
---

# Phase 01: Code Review Report

**Reviewed:** 2026-07-06T11:32:14Z
**Depth:** standard
**Files Reviewed:** 19
**Status:** issues_found

## Summary

Reviewed the walking-skeleton source: catalog (db/migrations/schema/writer), the
four CLI verbs, config, events, identity, the macOS platform adapter, and the
scan pipeline (walk/hash/health/signals).

**Safety invariant (NFR-1) holds.** I traced every source-side filesystem call:
hashing is `blake3.update_mmap` (read-only mmap), header sniffing uses
`open(path, "rb")`, the walk uses only `os.scandir`/`stat`, and the JSONL audit
sink writes only next to the catalog on the destination side. No write-mode
`open`, `rename`, or `unlink` targets a source path. `diskutil mount readOnly`
is a read-only remount. Good.

However, two BLOCKERs undermine core value **G1 (completeness with proof)** and
**NFR-2 (interruption tolerated everywhere)**: (1) a single metadata-read
(`stat`) failure on a source file aborts the entire scan and creates a poison
file that also blocks every resume, and (2) the single catalog writer thread can
die on a write error, silently dropping already-hashed rows and then deadlocking
every producer. Both defeat the "no drive retired without proof every file is
verified or excluded" guarantee. The remaining warnings concern resume metrics,
a non-functional macOS SMART probe, and the audit-trail atomicity claim.

## Narrative Findings (AI reviewer)

## Critical Issues

### CR-01: Uncaught `entry.stat()` in the walk aborts the whole scan on any metadata read error (poison file blocks resume forever)

**File:** `src/diskarchiver/scan/walk.py:158` (also symlink/file dispatch at :118, :139)
**Issue:** `_make_entry` calls `st = entry.stat(follow_symlinks=False)` with no
error handling. In `_walk_dir` only the *directory-descent* stat (line 127) is
wrapped in `try/except OSError`; the regular-file and symlink branches are not.
On failing media — the exact scenario the health monitor exists for — `lstat`
can raise `OSError`/`EIO`. That exception propagates out of the `walk` generator,
past `pipeline.scan_drive`'s `for entry in source` loop (the `try/except OSError`
in `_handle` only guards the *hash* read, not the walk), and aborts the entire
scan with a traceback. FR-S4 ("record, never abort on isolated error") is
defeated: the file gets no `files.error` row.

Worse for NFR-2/resume: because the failing path is never recorded, it is never
in `skip_paths` on the next run, so the re-walk hits the same `stat` and aborts
again. The generation can *never* progress past that file — a permanent poison
file that blocks completion, so the drive can never reach a proof of
completeness (G1).

The existing test (`tests/integration/test_read_errors.py`) only exercises a
`chmod 000` file, which fails at *open/read* time (caught in `_hash`); `stat`
still succeeds because it needs only parent-dir permission. The metadata-error
path is untested.

**Fix:** Wrap the per-entry stat so a metadata failure becomes a durable FR-S4
error row and the walk continues:
```python
def _make_entry(entry, abs_path, rel, name, platform, seen_inodes, *, is_regular, extra_flags):
    try:
        st = entry.stat(follow_symlinks=False)
    except OSError as exc:
        nfc, path_raw = _relpath_nfc(rel)
        return WalkEntry(
            abs_path=abs_path, path=nfc, path_raw=path_raw,
            size=0, mtime=None, birthtime=None,
            flags=extra_flags | FLAG_SYMLINK if not is_regular else extra_flags,
            is_regular=False,  # unreadable metadata → not hashable
            # carry the errno so the pipeline can write files.error (add a field)
        )
    ...
```
Prefer adding an `error: str | None` field to `WalkEntry` so the pipeline records
`errno=...` for the path (making it appear in `skip_paths` on resume). At minimum,
the walk must not let an `OSError` escape the generator.

### CR-02: CatalogWriter thread death silently drops committed work and deadlocks all producers

**File:** `src/diskarchiver/catalog/writer.py:60-97` (with `submit`, :48-50)
**Issue:** `_run` wraps the drain loop in `except BaseException` and stashes the
error in `self._error`, then the thread returns. `self._error` is only re-raised
in `close()`. Meanwhile:

1. If `_flush` raises (e.g. destination `SQLITE_FULL`/`SQLITE_IOERR` — very
   plausible during a multi-TB campaign), the current batch **and every
   subsequently submitted row are lost**: `pending` is never flushed and the
   thread is dead.
2. `submit()` calls `self._queue.put((sql, rows))` which blocks when the queue is
   full (`maxsize=10_000`). With the consumer thread dead, `pipeline.scan_drive`
   keeps iterating and submitting; after ~10k files the queue fills and `put`
   **blocks forever**. The scan hangs with no progress and no surfaced error;
   `writer.close()` in the `finally` is never reached because the producer loop
   never returns.

Net effect on a real scan: a transient destination write error turns into an
indefinite hang plus silent loss of already-hashed rows — a data-integrity and
liveness failure that directly violates the completeness-with-proof guarantee.

**Fix:** Make writer death fail fast and visibly to producers. E.g. set an
`threading.Event` on error and have `submit` check it and raise, and/or use a
timeout on `put` that re-checks liveness:
```python
def submit(self, sql, rows):
    if self._error is not None or not self._thread.is_alive():
        raise RuntimeError("catalog writer thread has died") from self._error
    while True:
        try:
            self._queue.put((sql, rows), timeout=1.0)
            return
        except queue.Full:
            if self._error is not None or not self._thread.is_alive():
                raise RuntimeError("catalog writer thread has died") from self._error
```
Also surface the flush error path in `scan.py` by marking the `scans` row
`failed`/`interrupted` when `writer.close()` raises (see WR-04).

## Warnings

### WR-01: `bytes_hashed` is under-counted after a resume, corrupting the scan's proof metric

**File:** `src/diskarchiver/scan/pipeline.py:147-169`, written back in `src/diskarchiver/commands/scan.py:161-165`
**Issue:** On a resumed generation, already-finished paths take the fast path
(`entry.path in skip → files_skipped += 1; return`) and never add to
`stats.bytes_hashed`. When the resumed run completes, `scan.run` overwrites
`scans.bytes_hashed` with only the *resumed portion's* bytes, discarding the
bytes hashed by the interrupted run(s). `files_seen` happens to end correct
(the walk re-counts every entry), but `bytes_hashed` systematically undercounts
after any `kill -9`. Since bytes-hashed is a completeness/verification metric
feeding `status`, this makes the proof numbers wrong precisely for the
interrupted drives NFR-2 is meant to protect. (The chaos test asserts hashes and
row counts but never checks `bytes_hashed`.)
**Fix:** Either seed `stats.bytes_hashed` from the already-committed rows of this
`scan_id` before walking, or compute `scans.bytes_hashed` from a
`SELECT SUM(size) WHERE scan_id=? AND hash IS NOT NULL` at completion instead of
from the in-process counter.

### WR-02: macOS SMART probe is passed a mount point, not a device node — `prefail` gating never fires

**File:** `src/diskarchiver/commands/attach.py:148`, `src/diskarchiver/platform/macos.py:123-148`
**Issue:** `attach.run` calls `platform.query_smart(mount_point)` where
`mount_point` is the `/Volumes/...` path. `MacOSPlatform.query_smart` passes that
straight to `smartctl --json -H -d <type> <device>`. `smartctl` expects a device
node (`/dev/diskN`); given a mount path it errors for every `-d` type, all
exceptions are caught, and the method returns `SMART_UNAVAILABLE`. Result: the
FR-D5 SMART `prefail` gate (`smart_blocks_scan`) can never trigger on macOS — the
whole SMART-at-attach feature is effectively dead code in M0, silently reducing
health coverage to the read-error monitor alone.
**Fix:** Resolve the backing device node before probing (e.g. from
`diskutil info -plist` → `DeviceNode` / parent whole-disk) and pass that to
`query_smart`. Add an integration test that asserts a `prefail` fixture actually
gates scanning.

### WR-03: Audit-trail JSONL append is not transactional — the "counts stay equal" invariant is violated on rollback/crash

**File:** `src/diskarchiver/events.py:73-105`
**Issue:** `emit` writes the JSONL line *before* the caller commits and the module
docstring claims "neither half can be committed without the other" and the row
count and line count "stay equal." That is not true: the JSONL append is a plain
file write, not part of the SQLite transaction. If any later statement in the
same op fails, or the process crashes, or `conn.commit()` fails after `emit`
returned (e.g. `attach` emits `attach`, then `accept-risk`, then updates
`devices`, then commits), the `events` rows roll back but the JSONL line(s)
remain — recording state changes that never happened. This breaks the FR-R2
completeness/non-repudiation contract the module advertises.
**Fix:** Buffer JSONL lines and append+fsync them only *after* the caller's commit
succeeds (an outbox/commit-hook), or reconstruct the JSONL from the `events`
table rather than dual-writing pre-commit. At minimum, correct the docstring so
the guarantee is not overstated, and make readers tolerant of orphan lines.

### WR-04: Writer flush errors surface as a raw traceback and leave the scan row in a misleading state

**File:** `src/diskarchiver/commands/scan.py:141-165`, `src/diskarchiver/catalog/writer.py:52-57`
**Issue:** When the writer thread errored, `writer.close()` re-raises the stored
exception from inside the `with sleep_guard:` block. This propagates out of
`scan.run` as an unhandled traceback (not a `click.ClickException`), and the
`scans` row is left `running` with `files_seen`/`bytes_hashed`/`errors` never
updated — indistinguishable from a clean `kill -9`. The operator gets a stack
trace and a scan that will silently auto-resume next time as if merely
interrupted, masking a real destination write failure.
**Fix:** Catch the writer failure, mark the `scans` row `failed` (or
`interrupted`) with a recorded reason, emit a `scan-failed` event, and raise a
`click.ClickException` with an actionable message.

### WR-05: Optical `exclude_correctable_retries` config key is documented but never used

**File:** `src/diskarchiver/scan/health.py:138-152`, `src/diskarchiver/config.py:34`
**Issue:** The `optical` profile ships `exclude_correctable_retries: True` and the
module docstring states correctable-retry error counts are excluded, but
`_observe_optical` ignores `errno` entirely and never reads the flag. The knob is
a no-op: a user who set it to `False` expecting error-count-driven optical halts
would get no behavior change. Silent config keys are a maintenance trap and a
false contract.
**Fix:** Either implement the flag (branch on `errno` / correctable classification
when `exclude_correctable_retries` is False) or remove the key and the docstring
claim so config reflects actual behavior.

---

_Reviewed: 2026-07-06T11:32:14Z_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_
