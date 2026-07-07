---
phase: 02-disposition-ingest-dedup-m1
plan: 08
subsystem: infra
tags: [preflight, platform, destination, EXDEV, atomic-rename, CAS, events, FR-I7, FR-I8, NFR-10]

# Dependency graph
requires:
  - phase: 02-01
    provides: migration 002 (M1 tables) + catalog RW open path
  - phase: 02-02
    provides: preflight-dest verb registration + interface-first run() stub in cli.py
provides:
  - DestinationCapabilities dataclass (FATAL + DEGRADE facts + probe_errors) on the Platform interface
  - concrete Platform.probe_destination portable probe set (EXDEV/basic-rw/free-space/case/mtime/path/filename/small-files)
  - base probe_birthtime_settable degrade-default (False) + macOS setattrlist set-and-read-back override
  - commands/preflight_dest.run() D2-20 fatal-vs-degrade verdict + FR-I7 events persistence + non-zero HARD-BLOCK
  - latest_preflight_verdict(conn, dest) capture/ingest/apply gate helper (fail/absent → refuse)
affects: [02-12 capture, 02-13 ingest, 02-15 real-mount M1 gate, apply/watch (M3)]

# Tech tracking
tech-stack:
  added: []  # stdlib os/errno/shutil/time/ctypes only — zero new dependencies (locked stack)
  patterns:
    - "Probe = Platform, verdict = core (Architectural Responsibility Map): probe_destination reports raw facts; the D2-20 verdict lives in the command."
    - "Fail-safe FATAL defaults: a probe that errors leaves its fact conservative (False/None), never a healthy default (DD-11/G-13)."
    - "Audit-safe destination writes: method-style Path.open('wb') (never builtin write-mode open / write_bytes) so the NFR-1 static source-write audit stays clean."

key-files:
  created:
    - src/diskarchiver/commands/preflight_dest.py
    - tests/unit/test_preflight_probes.py
    - tests/integration/test_preflight_dest.py
  modified:
    - src/diskarchiver/platform/base.py
    - src/diskarchiver/platform/macos.py
    - tests/unit/test_cli_verbs.py

key-decisions:
  - "same_filesystem probes BOTH staging→archive AND staging→INGEST cross-directory renames; either EXDEV is FATAL (FR-I8)."
  - "The preflight-dest event is emitted BEFORE deciding exit so a fail is always audited (FR-I7 no-gap)."
  - "latest_preflight_verdict treats an absent verdict as {} so the downstream gate refuses on absence, not just on fail (FR-I8)."

patterns-established:
  - "DestinationCapabilities: additive frozen dataclass mirroring VolumeIdentity/SmartResult; 02-07 extends the same base.py/macos.py cleanly."
  - "Every probe file uses the .dap-probe- prefix and is swept in a finally; only scratch is removed, real CAS dirs stay."

requirements-completed: [FR-I7, FR-I8, NFR-10]

# Metrics
duration: ~40min
completed: 2026-07-07
---

# Phase 2 Plan 08: Destination-capability preflight (`preflight-dest`) Summary

**`preflight-dest` machine-checks a runtime destination against the FR-I7 capability set, HARD-BLOCKS the D2-20 fatal subset (EXDEV cross-directory rename / basic create-rename-delete / free-space reporting), warns-and-degrades everything else, and persists a verdict to `events` that gates all downstream capture/ingest/apply (FR-I8).**

## Performance

- **Duration:** ~40 min
- **Tasks:** 2/2
- **Files modified:** 6 (3 created, 3 modified)
- **Commits:** 5 (2 TDD RED + 2 GREEN + this docs commit)

## Accomplishments

### Task 1 — Destination-capability probes on the Platform interface (FR-I7/I8, D2-20)
- Added the frozen `DestinationCapabilities` dataclass to `platform/base.py` carrying the full FR-I7 fact set as raw observations: FATAL facts (`same_filesystem`, `basic_rw`, `free_bytes`), DEGRADE facts (`birthtime_settable`, `case_sensitive`, `mtime_granularity_s`, `max_component_bytes`, `max_path_bytes`, `filename_ok`, `small_files_per_s`), plus `probe_errors`.
- Added a **concrete** `probe_destination(dest_root)` on the base class (not abstract — skeletal Linux/Windows adapters inherit a working probe). It makes `staging/`/`INGEST/`/`archive/`, then runs each probe fenced in its own `try/except OSError`; the cross-directory `os.replace` probe treats `errno.EXDEV` as `same_filesystem=False` (FATAL) and never lets a single probe failure abort the rest. All probe scratch uses the `.dap-probe-` prefix and is swept in a `finally`.
- Added `probe_birthtime_settable` as a base degrade-default (`False`), and a real macOS override in `platform/macos.py` doing a `setattrlist(2)` (`ATTR_CMN_CRTIME`, ctypes) set + read-back through the existing `read_birthtime`, returning `True` only on a matching round-trip and `False` on any failure (never raises).

### Task 2 — `preflight-dest` command (FR-I7/I8, NFR-10, D2-20)
- Created `commands/preflight_dest.py` with `run(config_path, dest, json_output=False)`: opens the catalog, resolves the Platform, probes the destination, applies the D2-20 fatal-vs-degrade verdict in core, emits the `preflight-dest` event (full capability set + `verdict`/`fatal_failures`/`warnings`) via the `events.emit → conn.commit()` dual-write **before** deciding exit, renders a width-aligned report (+ `--json`), and raises `click.ClickException` (non-zero) on any fatal failure.
- Added `latest_preflight_verdict(conn, dest)` (mirrors `scan._latest_attach_session`) returning the latest verdict detail or `{}` — the capture/ingest/apply gate that refuses on `fail` or absence (FR-I8).

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] `cli.py` delegator does not pass `dest` (cross-plan wiring gap)**
- **Found during:** Task 2 (full-suite regression check).
- **Issue:** The plan states 02-02's `cli.py` delegates `impl.run(config_path, dest, json_output)`, but the actual 02-02 `cli.py` delegates `impl.run(config_path, json_output)` with **no** `dest`. SPEC §11 shows `preflight-dest` taking no path argument (a config-derived destination), and `config.Config` has **no** `destination` field yet, so the CLI cannot supply a real `dest` today. Once `run()` was implemented, `test_cli_verbs.py::test_each_stub_resolves_and_reports_not_implemented[preflight-dest]` failed (the delegator passed `json_output` as `dest`, tripping a `TypeError`).
- **Fix:** Honored the explicit "do NOT modify `cli.py`" directive — left `cli.py` untouched. Removed the now-stale `preflight-dest` entry from the *not-yet-implemented stub* parametrization in `test_cli_verbs.py` (its `run()` is implemented; it remains asserted in `--help`). `run()` is fully exercised directly by `tests/integration/test_preflight_dest.py`.
- **Files modified:** `tests/unit/test_cli_verbs.py`
- **Commit:** Task 2 GREEN commit.
- **Follow-up required (human check):** A later plan (the one that adds `config.destination`) must wire `cli.py`'s `preflight-dest` command to resolve the destination from config and delegate `impl.run(config_path, dest, json_output)`; until then the command is not invocable end-to-end via the CLI (it is invocable/tested at the `run()` level). The real-mount M1 gate ("preflight passes on the user's runtime mount", SPEC §15) is validated in 02-15.

## Threat Model Compliance

- **T-0208-01 (FR-I8 EXDEV false-pass):** cross-directory rename EXDEV → FATAL `same_filesystem=False` → `verdict="fail"` → non-zero `ClickException` + persisted fail event; `latest_preflight_verdict` reports fail so downstream refuses. Proven by `test_exdev_cross_dir_rename_hard_blocks_and_records_fail` + `test_latest_preflight_verdict_read_back_gate`.
- **T-0208-02 (single probe aborts preflight):** every probe fenced; `probe_destination` never raises. Proven by `test_disk_usage_failure_degrades_free_bytes_and_records_error`.
- **T-0208-03 (probe writes to a source):** probes write only under `dest_root` via method-style opens; `.dap-probe-` scratch swept in `finally`; `test_no_source_write` static audit stays green; residue asserted absent.
- **T-0208-04 (fatal treated as healthy):** FATAL facts default conservative on any error.
- **T-0208-SC (package installs):** none — stdlib `os`/`errno`/`shutil`/`time`/`ctypes` only, zero new dependencies.

## Known Stubs

None. `run()` and all probes are fully implemented. The only outstanding wiring is the CLI-to-`run()` `dest` argument (see Deviation 1), which depends on a not-yet-existing `config.destination` field and is out of this plan's scope.

## Verification

- `uv run pytest tests/unit/test_preflight_probes.py tests/integration/test_preflight_dest.py -q` → 13 passed.
- `uv run pytest -q` (full suite) → 229 passed, 3 skipped (hardware/benchmark markers).
- `uv run ruff check` on all touched source + test files → clean.

## Self-Check: PASSED
