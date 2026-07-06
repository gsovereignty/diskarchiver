---
phase: 01-walking-skeleton
plan: 09
subsystem: catalog-writer / scan-command
tags: [nfr-2, liveness, completeness, writer-thread, gap-closure]
requires: [01-08]
provides:
  - "fail-fast CatalogWriter: observable thread death via threading.Event; submit() liveness-checked timeout-based put loop; non-blocking close() on a dead thread"
  - "scan-command destination-write-failure translation to click.ClickException with scans row left 'interrupted' + audited reason"
  - "committed-truth bytes_hashed (SUM(size) WHERE hash IS NOT NULL) accurate after kill-9 resume"
affects:
  - src/diskarchiver/catalog/writer.py
  - src/diskarchiver/commands/scan.py
tech-stack:
  added: []
  patterns:
    - "threading.Event death signal set in a finally: (every thread exit)"
    - "bounded timeout-based queue.put loop that re-checks liveness on queue.Full"
    - "FR-R2 dual-write audit event on the failure path (scan-interrupted)"
key-files:
  created:
    - tests/integration/test_writer_failure.py
  modified:
    - src/diskarchiver/catalog/writer.py
    - src/diskarchiver/commands/scan.py
decisions:
  - "No new scans column for the failure reason: recorded via a scan-interrupted audit event (FR-R2 dual-write) rather than a schema change — avoids an architectural change (Rule 4) and reuses the 01-07 audit pattern."
  - "bytes_hashed derived from committed rows for both the terminal UPDATE and the scan event (single source of truth) so the audit log and the scans row agree after resume."
metrics:
  duration: ~25 min
  completed: 2026-07-06
  tasks: 2
  files: 3
---

# Phase 01 Plan 09: Fail-Fast Catalog Writer + Destination-Write-Failure Surfacing Summary

Closes GAP #2 (BLOCKER): a dead catalog-writer thread is now observable and makes producers fail fast and visibly instead of hanging forever, and a destination-write failure surfaces as a clean `click.ClickException` with the scans row left resumable and already-hashed rows preserved (NFR-2 liveness + completeness).

## What Was Built

### Task 1 — Fail-fast `CatalogWriter` (`catalog/writer.py`)
- Added `self._dead = threading.Event()`, set in a `finally:` inside `_run` so it fires on **every** thread exit (clean `_STOP` return or `except BaseException`), guaranteeing a blocked producer can always observe termination.
- Rewrote `submit()`: a `_raise_if_dead()` liveness/error check up front, then a bounded `queue.put(item, timeout=0.5s)` loop that on `queue.Full` re-checks liveness and re-raises the captured write error rather than looping forever. Healthy backpressure is preserved; a full queue after writer death converts to a prompt raise.
- Made `close()` safe on a dead thread: it no longer issues an unconditional blocking `_STOP` put; it only enqueues the sentinel while the thread is alive (also via a bounded loop), then joins and re-raises `self._error`.
- `_flush`/batching semantics and the single-writer connection are unchanged.

### Task 2 — Scan-command failure translation + regression test
- `commands/scan.py`: the Plan-01-08 outer wrapper now names the **destination-catalog write failure** (with the underlying error string) instead of emitting a raw `sqlite3` traceback, marks the scans row `status='interrupted'` (never stranded `running`), and records the reason via a new `scan-interrupted` audit event (FR-R2 dual-write). A `writer.close()`-time re-raise lands on the same path, so it never masks the original failure.
- Opportunistic (co-located): terminal `scans.bytes_hashed` is now derived from `SELECT COALESCE(SUM(size),0) FROM files WHERE drive_id=? AND scan_id=? AND hash IS NOT NULL`, so the value is accurate after a kill-9 resume (the in-memory `stats.bytes_hashed` only counts this generation's new bytes and under-counted). `files_seen`/`errors` still come from `stats`. The derived value is used for both the UPDATE and the `scan` event.
- `tests/integration/test_writer_failure.py`: deterministic forced-flush failure (a batch targeting a nonexistent table → `sqlite3.OperationalError` on flush). Proves (a) `submit()` raises within a bounded 3 s (worker thread `join(timeout=3.0)` then `is_alive()` is False — no hang), (b) the error is surfaced not swallowed, (c) rows committed before the failure remain queryable. A second test proves `close()` does not hang on a dead writer and re-raises the captured error.

## Verification

- `uv run pytest -q tests/integration/test_writer_failure.py -x` → 2 passed
- `uv run pytest -q tests/unit/test_catalog.py -x` → 11 passed
- `uv run pytest -q -m "not slow and not hardware"` → 95 passed, 4 deselected (no regression, incl. kill-9 resume behavior)
- `uv run ruff check` clean on all edited files

## Threat Model Coverage

- **T-09-01 (DoS / indefinite hang)** — mitigated: `threading.Event` + liveness check + timeout-based put loop; `close()` never blocks on a dead thread.
- **T-09-02 (silent row loss / stranded `running`)** — mitigated: writer re-raises the captured error; scan.py translates to `click.ClickException`, marks `interrupted`, audits the reason; committed rows remain the checkpoint.
- **T-09-03 (no new source write)** — held: only the destination catalog write path touched; no new `open(...,'w'/'a')`.
- **T-09-04 (error string disclosure)** — accepted: local sqlite/OS error string, single-user local tool.

## Deviations from Plan

**1. [Rule 4 avoided → design choice] Failure reason recorded as an audit event, not a new `scans` column**
- The plan asked to mark the scans row "with a reason recorded". The `scans` table has no free-text reason column (only `status`, `errors` count). Adding a column is an architectural/schema change (Rule 4). Instead the reason is recorded via a `scan-interrupted` audit event using the existing FR-R2 dual-write pattern (01-07), keeping the schema unchanged. No user decision required — this is the lighter-weight option and matches an established pattern.

## Known Stubs

None.

## Self-Check: PASSED
- FOUND: src/diskarchiver/catalog/writer.py (149 lines, has threading.Event/_dead/is_alive)
- FOUND: src/diskarchiver/commands/scan.py (272 lines, ClickException + status='interrupted' + SUM(size) bytes_hashed)
- FOUND: tests/integration/test_writer_failure.py (127 lines)
- FOUND commit 9894a09 (Task 1)
- FOUND commit 201c99a (Task 2)
