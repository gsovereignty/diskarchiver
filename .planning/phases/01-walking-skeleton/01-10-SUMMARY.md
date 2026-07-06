---
phase: 01-walking-skeleton
plan: 10
subsystem: infra
tags: [platform-adapter, smart, smartctl, diskutil, macos, health, fr-d5]

# Dependency graph
requires:
  - phase: 01-walking-skeleton
    provides: "Platform boundary (query_smart tri-state), attach SMART gate, scan prefail refusal, HealthMonitor"
provides:
  - "Platform.resolve_device_node(mount) -> str | None: concrete base default (identity pass-through) + macOS override resolving the backing /dev/disk* whole-disk node via read-only diskutil info -plist"
  - "attach resolves the device node and passes it (not the /Volumes mount path) to query_smart, so a real SMART prefail is observable on macOS"
  - "query_smart fail-safe short-circuit: a falsy/None device -> unavailable (never healthy)"
  - "Regression coverage proving the prefail gate fires end-to-end through attach + scan"
affects: [health-monitoring, drive-retirement, platform-adapters, linux-windows-parity]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Device-node resolution behind the Platform boundary: mount path -> validated /dev block node before any smartctl probe"
    - "Strict /dev/disk<N>[s<N>] regex validation as an injection/command-safety guard (T-10-01) before handing a value to an external binary"

key-files:
  created:
    - tests/integration/test_smart_gate.py
  modified:
    - src/diskarchiver/platform/base.py
    - src/diskarchiver/platform/macos.py
    - src/diskarchiver/commands/attach.py
    - tests/conftest.py
    - tests/integration/test_health_faultinject.py

key-decisions:
  - "resolve_device_node is a concrete base default (identity pass-through), NOT @abstractmethod, so skeletal Linux/Windows adapters keep importing without an override (graceful degrade)"
  - "Prefer ParentWholeDisk (whole disk, e.g. /dev/disk4) over the slice-level DeviceNode so SMART probes the physical device; both are validated against a strict /dev/disk pattern before use"
  - "query_smart short-circuits a falsy device to 'unavailable' before the probe loop — a None node never reaches smartctl argv (fail-safe, D-11/G-13)"

patterns-established:
  - "External-binary argv hardening: resolve + strictly validate against a /dev/disk allow-pattern (reject non-/dev values and metacharacters) before subprocess use"

requirements-completed: [FR-D5]

# Metrics
duration: 5min
completed: 2026-07-06
---

# Phase 01 Plan 10: SMART Device-Node Resolution Summary

**attach now resolves the backing /dev/disk* whole-disk node (via read-only `diskutil info -plist`) and passes THAT node — not the /Volumes mount path — to smartctl, so the FR-D5 prefail gate is finally observable on macOS, proven end-to-end.**

## Performance

- **Duration:** ~5 min
- **Started:** 2026-07-06T13:43:14Z
- **Completed:** 2026-07-06T13:47:48Z
- **Tasks:** 2
- **Files modified:** 5 (1 created, 4 modified)

## Accomplishments
- Closed GAP #3: `attach` was passing the `/Volumes/...` mount path to `smartctl -d <type> <device>`, which requires a block-device node — every probe silently failed and the tri-state always collapsed to `unavailable`, so a real prefail could never be observed on the sole fully-supported platform.
- Added `Platform.resolve_device_node` (concrete base default returning the mount unchanged) with a macOS override that reads `ParentWholeDisk`/`DeviceNode` from a READ-ONLY `diskutil info -plist` call and validates the result against a strict `/dev/disk<N>[s<N>]` pattern (injection guard T-10-01).
- Wired `attach` to resolve the node first, pass it to `query_smart`, and record the resolved `device_node` in the attach event detail for auditability.
- Preserved the fail-safe: an unresolvable node / missing key / malformed plist / non-`/dev` value all yield `None` → `query_smart(None)` short-circuits to `unavailable` (never healthy, D-11/G-13); resolution only READS (NFR-1/G5).
- Added `tests/integration/test_smart_gate.py` proving both the device-node wiring (the resolved `/dev/disk*` node, not the mount path, reaches smartctl) and the end-to-end gate (prefail flags the device `suspect`, records `smart='prefail'`, and blocks scan without `--accept-risk`; `--accept-risk` waives it).

## Task Commits

Each task was committed atomically:

1. **Task 1: resolve_device_node behind the Platform boundary + wire attach** - `60486db` (fix)
2. **Task 2: prefail regression test — device-node wiring + end-to-end gate** - `bb8b671` (test)

## Files Created/Modified
- `src/diskarchiver/platform/base.py` - Added concrete `Platform.resolve_device_node` default (identity pass-through; documented that macOS overrides it)
- `src/diskarchiver/platform/macos.py` - `resolve_device_node` override (read-only `diskutil info -plist` → `ParentWholeDisk`/`DeviceNode`, `/dev/disk*` validation regex, returns `None` on any failure); `query_smart` falsy-device short-circuit to `unavailable`
- `src/diskarchiver/commands/attach.py` - Resolve the node before probing SMART; pass the resolved node (not the mount path) to `query_smart`; record `device_node` in the attach event detail
- `tests/conftest.py` - `fake_platform` exposes `resolve_device_node` (identity default)
- `tests/integration/test_smart_gate.py` - New regression suite (Test A device-node wiring; Test B end-to-end attach→scan gate + accept-risk waiver)
- `tests/integration/test_health_faultinject.py` - `prefail_platform` fake gains `resolve_device_node` (attach now calls it before `query_smart`)

## Decisions Made
- `resolve_device_node` is a concrete base default, not `@abstractmethod`, so the skeletal Linux/Windows adapters keep importing with no override (graceful degrade). Documented in the base docstring.
- Prefer `ParentWholeDisk` (whole disk) over the slice-level `DeviceNode` so SMART probes the physical device; both validated against `\A/dev/disk\d+(s\d+)*\Z` before use.
- The falsy-device short-circuit lives in `query_smart` (not only in `attach`) so any caller handing a `None` node is fail-safe.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] Pre-existing test's local fake platform lacked `resolve_device_node`**
- **Found during:** Task 2 (running the full `not slow and not hardware` suite)
- **Issue:** `tests/integration/test_health_faultinject.py::test_smart_prefail_gates_scan_until_accept_risk` builds its own `types.SimpleNamespace` platform (not the conftest `fake_platform`). Because `attach.py` now calls `platform.resolve_device_node(...)` before `query_smart`, that test's fake raised `AttributeError` and attach exited non-zero.
- **Fix:** Added `resolve_device_node=fake_platform.resolve_device_node` to the test's local `prefail_platform` (identity default, matching the base/conftest behavior).
- **Files modified:** tests/integration/test_health_faultinject.py
- **Verification:** `uv run pytest -q -m "not slow and not hardware"` → 92 passed, 4 deselected
- **Committed in:** bb8b671 (Task 2 commit)

---

**Total deviations:** 1 auto-fixed (1 bug)
**Impact on plan:** The fix is a direct, in-scope consequence of wiring `resolve_device_node` into attach (a new required call site). No scope creep.

## Issues Encountered
None beyond the deviation above.

## Threat Surface
All new subprocess use is list-argv form (no shell); the resolved node is validated against a strict `/dev/disk<N>[s<N>]` allow-pattern before it reaches `smartctl` (T-10-01). Resolution uses only the READ-ONLY `diskutil info -plist` verb — no `mount`/`unmount`/`erase`/`repair` (T-10-02, NFR-1/G5). No new security surface beyond the plan's threat register.

## Next Phase Readiness
- FR-D5 is now demonstrable on real macOS hardware: a genuine prefail is observable, flags the device suspect, and blocks scanning without `--accept-risk`.
- Linux/Windows adapters remain skeletal but keep importing (base default); a real Linux `resolve_device_node` (e.g. via `lsblk`/`findmnt`) is the natural follow-up for full NFR-12 parity.

## Self-Check: PASSED
- Files verified present: base.py, macos.py, attach.py, conftest.py, test_smart_gate.py
- Commits verified in git log: 60486db, bb8b671
- `resolve_device_node` present in base.py (1), macos.py (1), attach.py (2 references)

---
*Phase: 01-walking-skeleton*
*Completed: 2026-07-06*
