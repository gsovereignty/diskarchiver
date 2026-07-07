---
phase: 02-disposition-ingest-dedup-m1
plan: 13
subsystem: ingest
tags: [ingest, cas, staging, gate-1, teed-then-skipped, committed-truth, snapshot, fr-i5, d2-13, d2-21]

# Dependency graph
requires:
  - phase: 02-08
    provides: "latest_preflight_verdict gate (FR-I7) + config.destination presence"
  - phase: 02-09
    provides: "cas.store.stage_object (write-path verify), cas.cleanup.auto_clean_teed_then_skipped + _SKIP_DISPOSED_SQL"
  - phase: 02-10
    provides: "Gate-1 manifest.render + approve _top_level_groups/_decision (dir_decisions cascade)"
  - phase: 02-11
    provides: "snapshot_catalog(..., trigger='drive-ingested', conn=...) reusable entry point (D2-21)"
  - phase: 02-12
    provides: "capture produces classified drives + config.Config.destination field"
provides:
  - "commands.ingest.run(config_path, slug, pending=False) — the separate disposition-gated CAS staging pass"
  - "ingest <slug>: Gate-1 approval, keep+pending staging via the CAS write-path, teed-then-skipped reconciliation, committed-truth tally + FR-I2 advance gate + D2-21 drive-ingested snapshot"
  - "ingest --pending: FR-I5 deferred completion as a pure catalog query (§11.1), no persisted queue"
affects: [m1-gate, retirement-proof, watch-ingest]

# Tech tracking
tech-stack:
  added: []  # pure stdlib + existing pinned deps + intra-repo modules; zero installs
  patterns:
    - "Keep-set + advance gate + staged-keep tally all derived from COMMITTED objects.state (D2-13/WR-02) — never an in-memory counter"
    - "Single source of truth: the ingest keep-set references cas.cleanup._SKIP_DISPOSED_SQL so the tally/gate/auto-clean can never drift (G1)"
    - "state pending→staged flips through the ONE CatalogWriter STRICTLY after a verified publish (FR-I4); fail-resumable handler mirrors scan.py"
    - "Deferred queue (FR-I5) = catalog query only (§11.1); no table/file/in-memory structure"
    - "D2-21 auto-trigger: ingest owns only the snapshot_catalog call site; the crash-safe mechanism lives in 02-11"

key-files:
  created:
    - src/diskarchiver/commands/ingest.py
    - tests/integration/test_ingest.py
    - tests/chaos/test_ingest_resume.py
  modified:
    - tests/unit/test_cli_verbs.py

key-decisions:
  - "run signature stays the fixed 3-arg contract run(config_path, slug, pending=False); slug is None for --pending (matches the 02-02 cli.py delegator, untouched)."
  - "Gate-1 interactive approval is TTY-gated (sys.stdin.isatty): a real terminal offers the D2-18 bulk approve-all; a non-TTY run (tests / batch --pending) shows the complete manifest but leaves proposed skips for a later explicit `approve`. Staging correctness does NOT depend on approval — proposed skips are already skip-dominant and excluded from the keep-set."
  - "Destination taxonomy: absent/unreachable → graceful degrade (ingest-deferred, FR-I5); reachable but preflight != pass → hard refuse (FR-I7). Snapshots publish to the destination root; staging_root = <dest>/staging."
  - "A per-object IntegrityError OR unreadable source leaves the object pending and continues (drive stays classified, resumable); only a destination catalog-write failure (writer death) surfaces as a fail-resumable ClickException."

requirements-completed: [FR-I1, FR-I2, FR-I5, FR-D4]

# Metrics
duration: ~75min
completed: 2026-07-07
tasks: 3
files: 4
---

# Phase 2 Plan 13: `ingest` — Disposition-Gated CAS Staging Summary

**`ingest <slug>` runs the interactive Gate-1 skip-manifest approval, reconciles teed-then-skipped
objects out of the CAS (02-09 auto-clean), copies every disposition-keep, `pending` object sighted
on the drive into the content-addressed store through the 02-09 write-path (fsync +
re-hash-from-destination, so a torn copy is never recorded `staged`), and advances
`drives.status` `classified`→`ingested` ONLY when zero keep objects remain `pending` — with the
staged-keep tally and the advance gate BOTH derived from committed `objects.state` (never an
in-memory counter, D2-13/WR-02). The moment a drive reaches `ingested` it fires the 02-11
crash-safe `snapshot_catalog(..., trigger="drive-ingested")` (D2-21). `ingest --pending` completes
deferred copies on any re-attached drive as a pure catalog query (§11.1) — no persisted queue.**

## What was built

**`commands/ingest.py` — `run(config_path, slug, pending=False)`.** Mirrors the `scan`/`capture`
command lifecycle. The single-drive path: resolves the drive from its `mount_point` binding
(refusing an unbound drive); classifies the destination into `ready` / `deferred` (graceful
degrade, FR-I5) / `refuse` (preflight not passed, FR-I7); prechecks that every sighted object has a
resolved disposition (FR-I1); renders the Gate-1 skip manifest (TTY-gated bulk approve, D2-18);
runs the 02-09 teed-then-skipped auto-clean (D2-13); stages the keep∧pending set through
`cas.store.stage_object` inside the ONE `CatalogWriter` (flipping `objects.state` pending→staged
STRICTLY after a verified publish, FR-I4) wrapped in a fail-resumable handler; then computes the
committed-truth staged-keep tally + remaining-pending gate and — only on a zero-pending advance —
fires the D2-21 drive-ingested snapshot. `ingest --pending` enumerates the FR-I5 deferred queue as
a single catalog query (`_DEFERRED_DRIVES_SQL`: bound + reachable drives with a keep∧pending
object) and drives each through the identical helper — no persisted structure.

**Committed-truth SQL (G1).** `_KEEP_PENDING_ON_DRIVE_SQL`, `_KEEP_ON_DRIVE_SUBQUERY`,
`_STAGED_KEEP_COUNT_SQL`, and `_PENDING_KEEP_COUNT_SQL` all compose `cas.cleanup._SKIP_DISPOSED_SQL`
— the *same* keep-dominance skip predicate the teed-then-skipped auto-clean uses — so the ingest
keep-set, the classified→ingested gate, and the staged-keep tally are guaranteed to agree with the
`objects` table and with each other. A divergence here would retire a drive on a false proof; the
shared predicate makes that impossible.

## G1-critical invariants upheld

- **Committed-truth tally + gate (D2-13/WR-02):** the staged-keep count and the advance gate read
  committed `objects.state`; the kill-9 chaos test proves a resumed run reports a tally that
  matches `SELECT COUNT(*) ... WHERE state IN ('staged','archived')` exactly.
- **Partial never staged (FR-I4):** the state flip happens only after `stage_object` re-hashes from
  the destination; an `IntegrityError` (injected via a source/hash mismatch) leaves the object
  `pending` and the drive `classified`.
- **Teed-then-skipped never counted (D2-13):** a broad-teed object whose verdict is skip is
  reclaimed from the CAS and reset to `pending`, and is absent from the staged-keep tally.
- **Advance gate (FR-I2):** a drive advances to `ingested` only when zero keeps remain pending;
  a failed keep copy holds it at `classified` for a later `ingest --pending`.
- **Snapshot-on-ingested (D2-21):** a completing drive publishes a verified catalog snapshot with a
  `trigger="drive-ingested"` event; a drive that stays `classified` fires none.
- **No source write (NFR-1):** all writes are under the destination CAS via the 02-09 store; the
  source is opened read-only by `stage_object`.

## Task commits

1. **Tasks 1 & 2 (implementation):** `a897de2` (feat) — `ingest <slug>` + `ingest --pending` land
   in the one module (they share the keep-set staging helper, tally, advance gate, and snapshot
   call site), plus the `test_cli_verbs.py` stub-retirement.
2. **Task 3 (tests):** `ca21421` (test) — integration + kill-9 chaos proofs.

## Deviations from Plan

### Auto-fixed blocking issues (Rule 3 — directly caused by this plan's changes)

**1. [Rule 3 - Blocking] `ingest` removed from the not-yet-implemented stub assertions**
- **Found during:** Task 1 (filling the `run()` body).
- **Issue:** `tests/unit/test_cli_verbs.py` asserted `ingest` still prints "not yet implemented";
  implementing its `run()` (this plan's deliverable) made that assertion fail. `ingest` was the
  last remaining entry in the not-yet-implemented parametrization.
- **Fix:** Replaced the stub assertion with `test_ingest_no_slug_no_pending_exits_cleanly` (proves
  a clean no-slug/no-pending `ClickException`, never the old stub), added a dated NOTE mirroring the
  02-08/10/11/12/14 precedents in the same file, and retired the now-empty stub parametrization
  (dropping the unused `pytest` import). `ingest` remains asserted in the `--help` surface.
- **Files modified:** `tests/unit/test_cli_verbs.py`. **Commit:** `a897de2`.

### Design choices within plan latitude

- **Tasks 1 & 2 in one module commit.** The plan lists them as separate tasks, but `--pending`
  reuses Task 1's exact keep-set staging helper + committed-truth tally + advance gate + snapshot
  call site (Task 2 explicitly says "factor Task 1's loop into a reusable helper … so `--pending`
  calls the identical logic"). Splitting the single file into two commits would have been artificial;
  both behaviors are proven green together by the Task 3 gate.
- **Gate-1 approval is TTY-gated** (see key-decisions) so the autonomous test/batch paths never
  block on a prompt, while a real terminal still gets the D2-18 bulk approve. This honors D2-14/D2-18
  without adding an approval-mode parameter (the `run` signature is fixed by the 02-02 delegator).
- **Reused the private `cas.cleanup._SKIP_DISPOSED_SQL` and `approve._top_level_groups` /
  `approve._decision`.** Referencing the single G1 source-of-truth SQL (rather than duplicating the
  keep-dominance predicate) is the safer choice; `cleanup.py`/`approve.py` were not modified.

## Authentication Gates

None. No package installs (pure stdlib + already-pinned `blake3`/`click` + intra-repo modules;
T-02-13-SC accept). No external service, no runtime mount interaction in tests.

## Threat Model Compliance

- **T-02-13-01 (tally after resume):** tally is committed-state SQL, never a counter —
  `test_tally_from_committed_state` + `test_kill9_mid_ingest_resumes_with_committed_tally`.
- **T-02-13-02 (advance with a keep still pending):** gate on the committed remaining-pending count —
  `test_advance_gate_requires_zero_pending_keeps`; every transition is an FR-R4 `ingest` event.
- **T-02-13-03 (skip counted as staged-keep):** keep-set filters to non-skip-disposed; teed-then-
  skipped auto-cleaned — `test_teed_then_skipped_cleaned_and_not_counted` + `test_skip_never_staged`.
- **T-02-13-04 (partial staged, FR-I4):** flip only after re-hash-from-destination; injected
  mismatch asserts no `staged` row.
- **T-02-13-05 (cleanup removes a needed keep):** cleanup fires only for global-skip objects
  (02-09's gated predicate; sensitive/TM force-keep never eligible).
- **T-02-13-06 (source write):** `stage_object` opens sources read-only; only the destination CAS
  is written.
- **T-02-13-07 (drive retired without a recoverable snapshot):** `snapshot_catalog(...,
  trigger="drive-ingested")` fires on every advance — `test_snapshot_fires_on_drive_ingested`.

## Known Stubs

None. `ingest` and `ingest --pending` are fully implemented and test-proven.

## Verification

- `uv run pytest -q tests/integration/test_ingest.py tests/chaos/test_ingest_resume.py` → **12 passed**
  (11 integration + 1 chaos; primary gate).
- `uv run pytest -q -m "not slow and not hardware and not benchmark"` → **342 passed, 7 deselected**
  (no regression; the cli-verbs stub-surface stays truthful).
- `uv run ruff check` on `commands/ingest.py` + both test files + `test_cli_verbs.py` → clean
  (line-length 100, py313).
- Grep gates: `commands/ingest.py` derives its tally from `objects.state` (no in-memory staged
  counter feeds the summary/gate); no `CREATE TABLE`/persisted deferred structure (§11.1); calls
  `snapshot_catalog(..., trigger="drive-ingested", ...)` on the ingested advance (D2-21).

## Self-Check: PASSED

- Created files verified on disk: `commands/ingest.py`, `tests/integration/test_ingest.py`,
  `tests/chaos/test_ingest_resume.py`, `02-13-SUMMARY.md`.
- Commits verified in git log: `a897de2` (feat), `ca21421` (test).
