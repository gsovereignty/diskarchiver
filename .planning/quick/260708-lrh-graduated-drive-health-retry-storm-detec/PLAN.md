---
type: quick
slug: graduated-drive-health-retry-storm-detection
created: 2026-07-08
validate: true
---

# Quick Task: Graduated retry-storm detection for the `default` health profile

## Why
A single read >30 s currently trips an immediate halt on the `default`
(rotational/flash) profile and flags the drive `suspect`, forcing a manual
`--accept-risk` re-attach. On aging-but-recoverable media (the population this
tool evacuates) that is a false-positive: one marginal sector should not stop a
weeks-long campaign. The `optical` profile already models this correctly
(catastrophic single-timeout vs. consecutive-slow retry-storm). Bring that
graduated model to the `default` profile.

## Locked design (approved)
`_DEFAULT_HEALTH_PROFILES["default"]` (src/diskarchiver/config.py):
```
single_read_timeout_s     = 300   # was 30 — catastrophic single hang still trips immediately
slow_read_threshold_s     = 30    # a read slower than this is "slow"
consecutive_slow_reads_halt = 5   # 5 slow reads IN A ROW => retry-storm halt
consecutive_error_halt    = 5     # unchanged
media_kinds               = ["rotational", "flash"]  # unchanged
```

`HealthMonitor._observe_default` (src/diskarchiver/scan/health.py) — graduated
state machine, keep `accept_risk`/`_tripped` guards and the errno path:
- `latency > single_read_timeout_s` (300) → trip `single-read-timeout>300s`.
- elif `latency > slow_read_threshold_s` (30) → `_consecutive_slow += 1`; if
  `>= consecutive_slow_reads_halt` (5) → trip `retry-storm>=5x>30s`. (do NOT
  reset `_consecutive_errors` here.)
- else (fast read) → `_consecutive_slow = 0` (breaks the slow streak).
- errno path unchanged: errno set → `_consecutive_errors += 1`, trip at
  `consecutive_error_halt`; errno None → `_consecutive_errors = 0` (and it is a
  fast/clean read so `_consecutive_slow` resets too).

## Tasks
1. **Config defaults** — add the three keys to the `default` profile in
   `_DEFAULT_HEALTH_PROFILES`; keep `consecutive_error_halt` + `media_kinds`.
   Commit `feat(quick):`.
2. **Graduated `_observe_default`** — implement the state machine above.
   Commit `feat(quick):`.
3. **Tests** — extend the existing HealthMonitor unit tests
   (tests/unit/test_health*.py) to lock: isolated slow read → no halt; fast read
   resets the streak; 5 consecutive slow → halt; 1 read >300 s → halt; 5
   consecutive errno → halt; `accept_risk` suppresses all. Do NOT weaken the
   `optical` tests. Commit `test(quick):`.

## Verification
- `uv run pytest -m "not slow and not benchmark" -q` green; `uv run ruff check .` clean.
- The `optical` profile and its tests are untouched.
