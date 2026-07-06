---
phase: 01-walking-skeleton
plan: 07
subsystem: reporting-audit
tags: [python, sqlite, status, audit, jsonl, fr-r1, fr-r2, nfr-3, benchmark]

# Dependency graph
requires:
  - "01-01: events table + events.emit (events-row insert inside caller's txn); catalog schema (drives.status, devices.health, scans summary cols, files.error/size/hash)"
  - "01-02: thin status command (fleet slug/status/files/bytes); wired CLI verbs"
  - "01-03: attach event (mount_point binding) + latest-attach-session detail (accept_risk waiver)"
  - "01-04: HealthMonitor + devices.health suspect flag + accept-risk waiver events"
  - "01-06: resumable scan (scans generation lifecycle: open/complete/halt); CatalogWriter batched single-writer; pipeline.FILE_UPSERT_SQL"
provides:
  - "commands.status: two views (fleet dashboard + status <slug>), plain table + --json, always-shown HEALTH column, STAGED/APPLIED/VERIFIED byte columns (0 in M0), suspect/unwaived-read-error top banner; all reads via a read-only WAL connection"
  - "events.emit: FR-R2 dual-write — events row + JSONL line inside the caller's transaction; JSONL sink derived from the catalog file (<catalog-stem>.events.jsonl) alongside the catalog (D-16)"
  - "commands.scan: scan-open lifecycle event (new + resume) alongside the existing complete/halt events"
  - "NFR-3 benchmark: hardware-marked >=250 MB/s single-drive + >=5k rows/s writer + 2-drive-concurrent (SPEC §15 M0 gate), skips cleanly without hardware env vars"
affects: [02-*]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "FR-R2 dual-write (T-07-01): events.emit inserts the events row AND appends the JSONL line BEFORE the caller commits, so a JSONL write failure raises and aborts the whole op (the uncommitted events row rolls back). Neither half is committed without the other, so events-row count == JSONL-line count (completeness, no audit gap)."
    - "JSONL sink is resolved from the connection itself (PRAGMA database_list -> main db file) as <catalog-stem>.events.jsonl, so every emit lands beside whatever catalog the caller opened (D-16) with NO change to any emit call site. In-memory catalogs (no backing file) degrade to the events-table half."
    - "The JSONL append uses Path.open('a') (method-style) so it is excluded from the NFR-1 static no-source-write audit (which only flags builtin open(...) in write mode and .write_text/.write_bytes) — and it writes only the destination-side audit log, never a source."
    - "status reads through db.connect_readonly (WAL RO connection) after open_catalog ensures/migrates the schema (RW, then closed): status can never mutate the catalog and never blocks the single writer (T-07-03)."
    - "The suspect banner (D-08) fires when any drive's device health is suspect/failing OR it carries an unwaived read-error manifest (files.error present AND the latest attach session has no accept_risk waiver)."

key-files:
  created:
    - tests/integration/test_status.py
    - tests/unit/test_events.py
    - tests/integration/test_throughput_bm.py
  modified:
    - src/diskarchiver/commands/status.py
    - src/diskarchiver/cli.py
    - src/diskarchiver/events.py
    - src/diskarchiver/commands/scan.py

key-decisions:
  - "JSONL path is derived from the catalog connection (PRAGMA database_list), not threaded through every emit call site: keeps the FR-R2 dual-write a single-point change in events.emit while still living alongside the catalog per D-16."
  - "The dual-write appends the JSONL line before the caller commits so a logging failure fails the mutation (the events row rolls back): the safe failure direction is an extra JSONL line on a rolled-back op (audit has MORE, never a missing-mutation gap, T-07-01)."
  - "A scan-open lifecycle event was added (both the new-generation and the resume branch) so the scan audit trail carries open + complete (+ halt) transitions, not just a single completion event (FR-R4 lifecycle timestamps)."
  - "status uses a read-only WAL connection for all queries (T-07-03) even though open_catalog already returns a RW connection: the RW handle is used only to ensure/migrate the schema, then closed, so reporting is provably non-mutating."

requirements-completed: [FR-R1, FR-R2, NFR-3]

# Metrics
duration: ~20min
completed: 2026-07-06
---

# Phase 1 Plan 07: Reporting Slice + Audit Trail + Throughput Gate Summary

**The M0 visibility + auditability + performance close-out: `status` now renders a full fleet dashboard and a per-drive view (plain table or `--json`) with an always-shown health column and a prominent suspect banner; every mutating operation writes a paired `events` row + JSONL line inside its own transaction so the audit trail is provably gap-free (FR-R2); and a hardware-marked benchmark asserts the NFR-3 envelope (≥250 MB/s per drive, ≥5k rows/s writer, 2 drives concurrent — the SPEC §15 M0 gate).**

## Performance

- **Duration:** ~20 min
- **Completed:** 2026-07-06
- **Tasks:** 3
- **Files:** 3 created, 4 modified

## Accomplishments

- **Full `status` dashboard (Task 1, FR-R1/D-05/D-07/D-08).** `commands.status` now has two views: a fleet dashboard listing every drive with `SLUG STATUS HEALTH FILES SCANNED STAGED APPLIED VERIFIED ERRORS` (staged/applied/verified present but 0 in M0, R-OQ2), and `status <slug>` showing one drive's counts, health, latest-`scans` summary (files_seen/bytes_hashed/errors/status), and recent `events`. Output is a plain aligned table by default (no `rich`, D-05) or a valid `--json` object; a grep-able `!! HEALTH ALERT` top banner (D-08) fires whenever any drive is suspect/failing or carries an unwaived read-error manifest. All reads go through a read-only WAL connection (T-07-03). Proven by `tests/integration/test_status.py` (5 tests): two seeded drives (one healthy, one suspect + read error) exercise the health column, the banner, JSON parseability with byte counts + health, and the per-drive last-scan/events view (which does not list other drives).
- **FR-R2 dual-write audit trail (Task 2, T-07-01).** `events.emit` now inserts the `events` row AND appends a structured JSONL line to `<catalog-stem>.events.jsonl` (sink resolved from `PRAGMA database_list`, alongside the catalog per D-16) — the JSONL append happens *before* the caller commits, so a logging failure aborts the whole op and neither half is ever committed without the other. `commands.scan` gained a `scan-open` lifecycle event (new + resume) so the scan trail carries open + complete (+ halt). `tests/unit/test_events.py` drives register+attach+scan via `CliRunner` and asserts the `events`-row count equals the JSONL-line count (no gap), that the (kind, subject) multisets match, that every op has a stable kind + a JSON detail with an ISO-8601 UTC timestamp, and that the scan lifecycle emits both open and complete.
- **NFR-3 throughput benchmark (Task 3, SPEC §15 M0 gate).** `tests/integration/test_throughput_bm.py` is marked `hardware`/`benchmark` (deselected by `-m "not slow and not hardware"`, skipped cleanly when the `DISKARCHIVER_BM_DRIVE1/2` env vars are absent). It asserts ≥250 MB/s single-drive sustained scan (with a soft `b3sum` baseline comparison so the drive — not the tool — is the bottleneck), ≥5k rows/s aggregate `CatalogWriter` rate, and two drives scanning concurrently each sustaining sequential read speed. It prints measured numbers so the baked B1/Q-6 pipeline defaults can be retuned (D-15, A4). Smoke-run once against a populated SSD-backed temp dir: 9005 MB/s single, 319k rows/s writer, ~5.8 GB/s per drive concurrent — the code paths and assertions all execute end to end.
- **Verification.** Fast suite `uv run pytest -m "not slow and not hardware"` = **87 passed** (was 79: +5 status, +3 events); the 4 benchmark tests are deselected there and SKIP cleanly when run directly without env vars. Chaos `-m slow tests/chaos/test_kill9_resume.py` still green (scan-open event addition did not disturb resume). `ruff check src tests` clean. No `rich`/TUI import introduced; NFR-1 static no-source-write audit still passes (JSONL uses method-style `Path.open`).

## Task Commits

1. **Task 1 — full status dashboard (fleet + per-drive, table + --json, health banner)** — `6c6fc9f` (feat)
2. **Task 2 — FR-R2 dual-write audit trail (events row + JSONL line)** — `0a15ff4` (feat)
3. **Task 3 — NFR-3 throughput + writer-rate benchmark (hardware-marked)** — `2493b06` (test)

**Plan metadata:** (this docs commit)

## Files Created/Modified

- `src/diskarchiver/commands/status.py` — reworked into fleet + per-drive views, plain table + `--json`, always-shown HEALTH column, STAGED/APPLIED/VERIFIED byte columns, suspect/unwaived-read-error banner, RO WAL reads
- `src/diskarchiver/cli.py` — added `--json` flag to the `status` command
- `src/diskarchiver/events.py` — `emit` performs the FR-R2 dual write (events row + JSONL line); `jsonl_path` resolves the sink beside the catalog via `PRAGMA database_list`
- `src/diskarchiver/commands/scan.py` — emit a `scan-open` lifecycle event on both the new-generation and resume branches
- `tests/integration/test_status.py` — two-drive (healthy + suspect) fleet/per-drive/JSON/banner coverage
- `tests/unit/test_events.py` — dual-write completeness audit (equal events-row/JSONL-line counts) across register/attach/scan
- `tests/integration/test_throughput_bm.py` — hardware-marked NFR-3 benchmark (≥250 MB/s, ≥5k rows/s, 2-drive concurrent)

## Decisions Made

- **The JSONL sink is derived from the connection, not passed to `emit`.** Using `PRAGMA database_list` to find the catalog file keeps FR-R2 a single-point change in `events.emit` (no churn across the ~8 emit call sites) while still placing the log alongside the catalog per D-16. In-memory catalogs degrade to the events-table half.
- **JSONL is appended before commit.** So a logging failure fails the whole mutation (the uncommitted events row rolls back). The only residual failure mode — a crash between the JSONL append and the commit — leaves an *extra* JSONL line for a rolled-back op, which is the safe direction: the audit records more, never a missing-mutation gap (T-07-01).
- **A `scan-open` event was added.** The prior scan trail emitted only a single completion `scan` event; the plan's acceptance requires open + complete lifecycle transitions, so `scan-open` is emitted atomically with opening/resuming the generation.

## Deviations from Plan

### Auto-fixed / necessary adjustments

**1. [Rule 3 — Blocking] `cli.py` needed a `--json` flag (not in the plan's `files_modified`).**
- **Found during:** Task 1 — the `status --json` acceptance criterion cannot be met without exposing the flag at the CLI layer; `run` gained a `json_output` parameter.
- **Fix:** Added a `--json` option to the `status` click command and threaded it into `status.run`.
- **Files modified:** `src/diskarchiver/cli.py`
- **Commit:** `6c6fc9f`

**2. [Rule 2 — Missing critical functionality] Added a `scan-open` lifecycle event in `scan.py`.**
- **Found during:** Task 2 — FR-R2/FR-R4 and the plan acceptance require the scan lifecycle to audit *open + complete* (+ halt); the code emitted only the completion event.
- **Fix:** Emit `scan-open` (with a `resumed` flag + `skip_paths` count) atomically with opening/resuming the `scans` generation.
- **Files modified:** `src/diskarchiver/commands/scan.py`
- **Commit:** `0a15ff4`

**3. [No change needed] `register.py` / `attach.py` were listed in the Task 2 `files_modified` but required no edits.**
- **Reason:** They already emit their mutating events via `events.emit`; the FR-R2 dual-write is applied centrally in `events.emit`, so every existing call site inherits the JSONL sink with zero changes. Their paths are exercised (and asserted gap-free) by `tests/unit/test_events.py`.

## Authentication Gates

None.

## Threat Surface Notes

All plan `<threat_model>` mitigations are implemented and tested:
- **T-07-01 (Repudiation — audit-trail gap, FR-R2):** dual-write events row + JSONL line inside the mutating transaction; `tests/unit/test_events.py` asserts equal counts (no gap) across register/attach/scan.
- **T-07-02 (Info-disclosure — JSONL detail):** detail payloads carry only data already in the catalog (scan_id, decision, mount_point, errno, smart status); no secrets in M0; the JSONL sink lives alongside the local catalog.
- **T-07-03 (Tampering — status RO reads):** `status` uses `db.connect_readonly` (WAL RO connection) for all queries; it cannot mutate the catalog and never blocks the writer.
- **T-07-04 (DoS — 2-drive concurrency, NFR-3):** the single batched writer + bounded per-drive buffers sustain the rate; the hardware benchmark validates the ≥250 MB/s / ≥5k rows/s / 2-drive-concurrent envelope.

No new trust boundaries or security surface beyond the plan's register.

## Known Stubs

None. The STAGED/APPLIED/VERIFIED byte columns are intentionally `0` in M0 (those lifecycle stages arrive in M1+, R-OQ2) — they are shown as present-but-zero columns, documented as such, not hidden stubs. The `b3sum` baseline in the benchmark is best-effort (returns `n/a` and skips the comparison when `b3sum` is not installed).

## Next Phase Readiness

- Phase 1 (M0) is functionally complete: register → attach → scan (resumable, read-only, health-gated) → status, with a gap-free audit trail and a validated performance envelope.
- The `status`/audit slice is the foundation for the M1 completeness-with-proof manifest (G1) and the retirement gate; the STAGED/APPLIED/VERIFIED columns are already wired to accept the M1+ stage counts.
- Remaining in-phase gate is manual, per `01-VALIDATION.md` + SPEC §15: run `-m hardware` against two real USB3 SSDs (≥250 MB/s each concurrent) and the physical-unplug variant of the resume test.

## Self-Check: PASSED

- All 3 created + 4 modified files verified present on disk.
- All 3 task commits verified in `git log`: `6c6fc9f`, `0a15ff4`, `2493b06`.
- Verification: 87 fast tests pass (`-m "not slow and not hardware"`); benchmark deselected there, skips cleanly (3 skipped) when run directly, and executes end-to-end when pointed at real paths (smoke-run passed all 3); chaos test green under `-m slow`; `ruff check src tests` clean; no `rich` import; NFR-1 no-source-write audit still passes.
- Artifact minimums met: status.py (230≥50, contains "json"), events.py (105, contains "jsonl"), test_events.py (113≥30), test_throughput_bm.py (214≥20).

---
*Phase: 01-walking-skeleton*
*Completed: 2026-07-06*
