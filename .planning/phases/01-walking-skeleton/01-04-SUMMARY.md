---
phase: 01-walking-skeleton
plan: 04
subsystem: drive-health
tags: [python, click, sqlite, smart, health-monitor, fault-injection, tdd, safety]

# Dependency graph
requires:
  - "01-01: Platform ABC + macOS adapter (query_smart tri-state stub, SmartResult), config.py health_profiles baked defaults (B1/Q-1), WAL catalog (devices.health, scans.status incl 'halted-health'), events.emit()"
  - "01-02: thin per-drive scan pipeline (walk -> hash -> single writer); wired scan command"
  - "01-03: full attach flow (confirm/correct/new, contradiction gate, persisted mount_point binding + attach event stream that scan resolves against)"
provides:
  - "scan.health.HealthMonitor — two-profile (default/optical) read-error/latency state machine; verdict() ok|suspect; should_halt(); session-scoped accept_risk waiver (D-09/D-10)"
  - "scan.health.smart_is_healthy / smart_blocks_scan — SMART tri-state interpretation; 'unavailable' NEVER healthy (G-13), 'prefail' gates scan"
  - "platform.base SMART_PASSED/PREFAIL/UNAVAILABLE — canonical tri-state constants shared by adapters + health interpreter"
  - "macos.query_smart — full ordered -d probe (auto/sat/sat,12/sat,16/usbjmicron/usbsunplus/usbcypress) via smartctl --json; unavailable when absent (B4/Q-23)"
  - "attach: SMART-at-attach recording tri-state + accept_risk on the attach event; prefail warns+flags device suspect+gates scan; --accept-risk emits a session waiver event (D-10/FR-R2)"
  - "scan: prefail gate honoring the session waiver; per-drive HealthMonitor; on halt sets scans.status='halted-health' + device suspect + health-halt event (D-12)"
  - "pipeline.scan_drive: optional health_monitor (latency/errno fed per read; halts only this drive) + injectable hash_fn seam"
affects: [01-05, 01-06, 01-07]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "The read-error/latency monitor is the PRIMARY health signal (G-13); SMART is best-effort and 'unavailable' is never mapped to healthy"
    - "A health fault halts ONLY the faulting drive's pipeline (each drive owns its HealthMonitor); concurrent drives keep scanning (D-12)"
    - "The --accept-risk waiver is session-scoped and event-logged — it lives on the latest attach event, so a fresh attach without the flag re-arms monitoring automatically (D-10), no schema/state artifact"
    - "hash_fn injection seam on scan_drive lets a synthetic reader deterministically inject a read-error storm without real latency"

key-files:
  created:
    - src/diskarchiver/scan/health.py
    - tests/unit/test_health.py
    - tests/integration/test_health_faultinject.py
  modified:
    - src/diskarchiver/platform/base.py
    - src/diskarchiver/platform/macos.py
    - src/diskarchiver/scan/pipeline.py
    - src/diskarchiver/commands/attach.py
    - src/diskarchiver/commands/scan.py
    - src/diskarchiver/cli.py

key-decisions:
  - "The session-scoped --accept-risk waiver is persisted purely as an event on the attach session (accept_risk + smart in the attach event detail, plus a dedicated accept-risk event), NOT a new drives column — this satisfies D-10 (event-logged, fresh attach re-arms) with zero schema migration"
  - "SMART prefail at attach does NOT block the attach; it warns prominently, flags the device suspect, and gates the SCAN behind --accept-risk (scan reads the latest attach event) — matching 'the drive can only be scanned via --accept-risk'"
  - "Canonical SMART tri-state string constants live in platform.base and are re-exported by scan.health, so the adapter and the pure-core interpreter share one source of truth"
  - "The optical profile is latency/timeout-only (errno excluded) so correctable-retry counts never trip a slow-but-healthy DVD (Pitfall 6/G-24)"

requirements-completed: [FR-D5]

# Metrics
duration: ~15min
completed: 2026-07-06
---

# Phase 1 Plan 04: Drive-Health (SMART + Read-Error Monitor) Summary

**The drive-health slice: a two-profile (`default`/`optical`) read-error/latency `HealthMonitor` that trips `suspect` on the baked B1/Q-1 thresholds and halts ONLY the faulting drive (D-12), SMART tri-state at attach that never reads `unavailable` as healthy (G-13) and gates a `prefail` drive behind a session-scoped, event-logged `--accept-risk` waiver (D-10) — covered by TDD unit tests and a synthetic-storm fault-injection integration test.**

## Performance

- **Duration:** ~15 min
- **Completed:** 2026-07-06
- **Tasks:** 2
- **Files:** 3 created, 6 modified

## Accomplishments

- **Two-profile monitor + SMART interpretation (Task 1, TDD):** `scan/health.py` provides `HealthMonitor(media_kind, profiles=None, accept_risk=False)` selecting the `default` profile for rotational/flash and `optical` for optical (unknown/virtual → safe default). The `default` state machine trips on a consecutive read-error run (baked halt=5) or a single read past the 30 s timeout; isolated below-threshold errors do NOT trip (they are FR-S4 read errors) and a clean read resets the run. The `optical` state machine is latency/timeout-dominated — a single sector past 60 s, or ≥3 consecutive reads each past 30 s (the retry-storm signature), trips; correctable-retry error *counts* are excluded so a uniformly slow-but-healthy DVD does not read as failing (Pitfall 6/G-24). `verdict()` returns `ok|suspect`, `should_halt()` drives the pipeline halt, and the `accept_risk` session waiver suppresses trips for that instance only while a fresh monitor re-arms (D-10). `smart_is_healthy`/`smart_blocks_scan` interpret the tri-state — `unavailable` is never healthy (G-13), `prefail` gates scanning. 12 unit tests cover every branch.
- **SMART-at-attach + waiver + per-drive halt wiring (Task 2):** `macos.query_smart` now runs the full ordered `-d` probe (`auto`→`sat`→`sat,12`→`sat,16`→`usbjmicron`→`usbsunplus`→`usbcypress`) via `smartctl --json` with a per-attempt timeout, returning the tri-state and `unavailable` (never an exception) when smartctl is absent (B4/Q-23). `platform.base` now defines the canonical tri-state constants. `attach` queries SMART, records the tri-state + `accept_risk` on the `attach` event, warns+continues on `unavailable` (D-11), and on `prefail` warns prominently + flags the device `suspect`; `--accept-risk` emits a dedicated session waiver event (D-10). `scan` reads the latest attach session to gate a `prefail` drive behind the waiver, arms a per-drive `HealthMonitor`, and on `should_halt()` sets `scans.status='halted-health'`, flags the device `suspect`, and emits a `health-halt` event (leaving the drive NOT `scanned`). `pipeline.scan_drive` feeds each read's latency/errno to the monitor, halts only that drive (D-12), and exposes a `hash_fn` seam for synthetic fault injection. `cli` adds the `--accept-risk` flag.
- **Verification:** `tests/unit/test_health.py` (12) + `tests/integration/test_health_faultinject.py` (4) green; full suite `uv run pytest -m "not slow and not hardware"` = **65 passed**; ruff clean. Fault-injection proves: a read-error storm halts + flags suspect + audits `health-halt` + records `halted-health`; a concurrent healthy synthetic drive completes uninterrupted (D-12); `--accept-risk` records a waiver event and the scan proceeds past the fault; SMART `prefail` gates the scan until re-attach with `--accept-risk`.

## Task Commits

1. **Task 1 (RED): failing two-profile health + SMART tri-state tests** — `13ac141` (test)
2. **Task 1 (GREEN): two-profile health monitor + SMART interpretation** — `1f88a02` (feat)
3. **Task 2: SMART-at-attach gate, --accept-risk waiver, per-drive halt** — `696ff53` (feat)

**Plan metadata:** (this docs commit)

## Files Created/Modified

- `src/diskarchiver/scan/health.py` — `HealthMonitor` (two-profile state machine, session waiver), `smart_is_healthy`/`smart_blocks_scan`, re-exported tri-state constants
- `tests/unit/test_health.py` — profile selection, default + optical thresholds, waiver/re-arm, SMART tri-state
- `tests/integration/test_health_faultinject.py` — storm halt+suspect+audit, D-12 concurrency, waiver resume, prefail gate
- `src/diskarchiver/platform/base.py` — canonical `SMART_PASSED/PREFAIL/UNAVAILABLE` constants (single source of truth)
- `src/diskarchiver/platform/macos.py` — full ordered `-d` SMART probe via `smartctl --json`
- `src/diskarchiver/scan/pipeline.py` — optional `health_monitor` (latency/errno feed, halt-only-this-drive) + injectable `hash_fn`
- `src/diskarchiver/commands/attach.py` — SMART-at-attach, tri-state + waiver recording, prefail warn/flag/gate
- `src/diskarchiver/commands/scan.py` — session-waiver-aware prefail gate, per-drive monitor, halt handling + events
- `src/diskarchiver/cli.py` — `--accept-risk` flag on `attach`

## Decisions Made

- **Waiver is event-only, no schema change.** `--accept-risk` state is carried in the `attach` event detail (`accept_risk`, `smart`) plus a dedicated `accept-risk` event; `scan` reads the *latest* attach event for the slug. This is exactly D-10 ("session-scoped, event-logged; a fresh attach re-arms") and avoided a `drives` column + forward-only migration (which would have bumped `SCHEMA_VERSION` — out of proportion for a session flag).
- **Prefail gates the scan, not the attach.** Attach still binds and warns prominently + flags the device `suspect`; the gate is enforced at `scan` time by reading the attach session, matching "the drive can only be scanned via `--accept-risk`."
- **Tri-state constants centralized in `platform.base`** and re-exported by `scan.health` so the adapter and the pure-core interpreter never drift.
- **Optical trip ignores errno** (latency/timeout only) to embody `exclude_correctable_retries` — a slow-but-healthy DVD must never be mistaken for failing (Pitfall 6).

## Deviations from Plan

### Auto-fixed / necessary adjustments

**1. [Rule 3 - Blocking] Acceptance grep targeted `macos.py`; kept the probe list there.**
- **Found during:** Task 2 verification.
- **Issue:** Initially the ordered `-d` probe tuple was defined in `platform/base.py`, but the plan's key-requirement acceptance greps `src/diskarchiver/platform/macos.py` for `sat|usbjmicron` — which then failed.
- **Fix:** Moved the probe tuple back into `macos.py` (`_SMART_PROBE_DEVICE_TYPES`); `base.py` retains only the canonical tri-state constants, which `health.py` re-exports (keeping `base.py` a meaningful, load-bearing change per the plan's `files_modified`).
- **Files modified:** `src/diskarchiver/platform/base.py`, `src/diskarchiver/platform/macos.py`, `src/diskarchiver/scan/health.py`
- **Commit:** `696ff53`

### Notes on plan `files_modified`
- All eight plan-listed files were touched, plus `src/diskarchiver/cli.py` (the `--accept-risk` flag must be surfaced on the `attach` verb for the waiver to be reachable — Rule 2, required for the D-10 feature to function). No architectural changes.

## Authentication Gates

None.

## Threat Surface Notes

All plan `<threat_model>` mitigations are implemented and tested:
- **T-04-01 (DoS/Integrity — grinding a failing drive):** the two-profile monitor halts the faulting drive and flags `suspect`; reads resume only via `--accept-risk` (`test_read_error_storm_halts_drive_and_flags_suspect`, `test_accept_risk_waiver_resumes_past_injected_fault`).
- **T-04-02 (Spoofing — SMART absence as healthy):** tri-state with `smart_is_healthy` returning False for `unavailable`/`prefail`; read-error monitor is the primary signal (unit tests + prefail gate test).
- **T-04-03 (Tampering — hiding a failing drive):** thresholds are baked-in defaults (D-15); `--accept-risk` is session-scoped and event-logged (`accept-risk` event) so any relaxation is in the audit trail.
- **T-04-04 (DoS — one bad drive stalls others):** per-drive monitor halts only the faulting pipeline; verified by the concurrent fault-injection test (D-12).
- **T-04-05 (Repudiation):** SMART result, halt, and waiver each emit an `events` row (`attach`/`accept-risk`/`health-halt`).

No new trust boundaries or security surface beyond the plan's register.

## Known Stubs

None. `smartctl` is not installed in this environment, so the live SMART-at-attach path returns `unavailable` (tri-state, never healthy) — this is the documented, correct degraded behavior (G-13), not a stub; the read-error/latency monitor is the primary signal and is fully exercised. Real-drive validation of the baked B1/Q-1 numbers and the live `smartctl` prefail path (needs `brew install smartmontools` + a suspect/scratched drive) remains the in-phase manual gate per 01-VALIDATION.md and CONTEXT D-09.

## Next Phase Readiness

- Plan 01-05 (content signals / walk fidelity) and 01-06 (no-write audit) build on the same reader stage; the `health_monitor` + `hash_fn` seams are stable extension points.
- The `devices.health` verdict and the `health-halt`/`accept-risk` event stream feed the `status` health column + banner (D-08, Plan 01-07 / already scaffolded in 01-02 status).

## Self-Check: PASSED

- All 3 created + 6 modified files verified present on disk.
- All three task commits verified in `git log`: `13ac141`, `1f88a02`, `696ff53`.
- Plan verification: 65 tests pass (`-m "not slow and not hardware"`); ruff clean; all acceptance greps satisfied (macos `sat|usbjmicron`; health `optical`/`suspect`; attach `query_smart|accept-risk`; scan `health|monitor|suspect`); artifact minimums met (health.py 156≥60, test_health.py 125≥40, test_health_faultinject.py 232≥30).

---
*Phase: 01-walking-skeleton*
*Completed: 2026-07-06*
