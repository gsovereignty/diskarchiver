---
type: quick-summary
slug: graduated-drive-health-retry-storm-detection
created: 2026-07-08
completed: 2026-07-08
status: complete
---

# Quick Task Summary: Graduated retry-storm detection for the `default` health profile

## One-liner
Ported the optical profile's graduated latency model to the `default`
(rotational/flash) health profile so a single marginal >30 s read no longer
false-positives a drive `suspect` — only a catastrophic >300 s hang or a
>=5-in-a-row slow-read retry-storm halts, matching aging-but-recoverable media.

## What changed

### Task 1 — Config defaults (`feat(quick)`, `004776b`)
`_DEFAULT_HEALTH_PROFILES["default"]` in `src/diskarchiver/config.py`:
- `single_read_timeout_s` 30 -> 300 (catastrophic single hang still trips immediately)
- added `slow_read_threshold_s = 30`
- added `consecutive_slow_reads_halt = 5`
- `consecutive_error_halt = 5` and `media_kinds = ["rotational", "flash"]` unchanged

### Task 2 — Graduated `_observe_default` (`feat(quick)`, `8cebecd`)
`HealthMonitor._observe_default` in `src/diskarchiver/scan/health.py` now mirrors
`_observe_optical`:
- `latency > single_read_timeout_s` (300) -> trip `single-read-timeout>300s`
- elif `latency > slow_read_threshold_s` (30) -> `_consecutive_slow += 1`; trip
  `retry-storm>=5x>30s` at `consecutive_slow_reads_halt`. Does NOT reset
  `_consecutive_errors` in this branch.
- else (fast read) -> `_consecutive_slow = 0`
- errno path unchanged: errno set -> `_consecutive_errors += 1`, trip at
  `consecutive_error_halt`; errno None -> `_consecutive_errors = 0`.
- `accept_risk`/`_tripped` guards (in `observe`) retained.

### Task 3 — Tests (`test(quick)`, `ce0c433`)
Extended `tests/unit/test_health.py` to lock the six semantics:
- isolated slow read -> no halt (new)
- fast read resets the slow streak (new)
- 5 consecutive slow reads -> retry-storm halt (new)
- single read >300 s -> immediate halt (updated from the old 30 s case)
- 5 consecutive errno -> halt (pre-existing)
- `accept_risk` suppresses all (pre-existing)

Also aligned the `health.py` module docstring and the test-module docstring to
the new default semantics.

## Deviations from plan

**Updated the pre-existing `test_default_single_read_timeout_trips` test.**
Under the old design a single 31.0 s read tripped an immediate halt; the locked
design makes 31.0 s a slow read (>30, <300) that no longer trips alone. The test
was updated to use 301.0 s (a catastrophic hang) — required by the locked
semantics, not a weakening. Docstrings in `health.py` and the test module were
updated for accuracy (folded into the Task 3 commit).

The `optical` profile and its tests were left completely untouched.

## Verification
- `uv run pytest -m "not slow and not benchmark" -q` -> 505 passed, 1 skipped, 16 deselected.
- `uv run ruff check .` -> All checks passed.

## Self-Check: PASSED
- `src/diskarchiver/config.py` — modified (default profile keys present)
- `src/diskarchiver/scan/health.py` — modified (graduated state machine)
- `tests/unit/test_health.py` — modified (six semantics locked)
- Commits `004776b`, `8cebecd`, `ce0c433` present in git log.
