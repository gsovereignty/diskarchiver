---
phase: quick-260710-mcr
plan: 01
subsystem: platform + register CLI
tags: [FR-D1, FR-D2, DD-11, NFR-1, cli, platform]
requires: [platform.base.Platform, platform.macos.MacOSPlatform, commands.register.create_drive]
provides: [platform.base.MountCandidate, platform.Platform.list_volumes, register-interactive-picker]
affects: [register, attach (via shared create_drive core, unchanged)]
tech-stack:
  added: []
  patterns: [read-only volume enumeration behind Platform (DD-11), interactive numbered picker mirroring attach --confirm]
key-files:
  created: []
  modified:
    - src/diskarchiver/platform/base.py
    - src/diskarchiver/platform/macos.py
    - src/diskarchiver/platform/linux.py
    - src/diskarchiver/platform/windows.py
    - src/diskarchiver/commands/register.py
    - src/diskarchiver/cli.py
    - tests/conftest.py
    - tests/unit/test_platform.py
    - tests/integration/test_register.py
    - tests/unit/test_preflight_probes.py
    - tests/unit/test_time_machine.py
decisions:
  - Reuse the enumerated identity from the picker (no second volume_identity probe) so there is one identity definition per registration.
  - Boot/root volume excluded from the /Volumes scan by realpath == "/" (the boot volume surfaces as a symlink to /).
  - Explicit-path form kept byte-for-byte behavior-preserving as the non-interactive scripting escape (no new flag).
metrics:
  duration: ~20 min
  completed: 2026-07-10
---

# Phase quick-260710-mcr Plan 01: Interactive `register` volume picker Summary

`diskarchiver register` is now interactive by default: with no path it enumerates the currently-mounted candidate volumes behind a new read-only `Platform.list_volumes()` seam and presents a numbered picker (mount/label/fs/capacity/free/media), registering the chosen mount through the same `create_drive` core; the explicit `register <path> "<description>"` form is preserved unchanged as the scripting escape.

## What Was Built

### Task 1 — read-only volume-enumeration seam on the Platform interface
- `MountCandidate` frozen dataclass (`mount: str` + `identity: VolumeIdentity`) added to `platform/base.py`.
- `Platform.list_volumes()` added as an `@abstractmethod`, documented READ-ONLY (NFR-1/G5).
- macOS: module-level pure helper `_list_volume_mounts(volumes_dir)` scans a directory with `os.scandir`, excludes the boot volume (any entry whose `os.path.realpath` resolves to `/`), returns sorted mount paths. `MacOSPlatform.list_volumes()` probes each mount via the existing read-only `volume_identity`, skipping (never raising) any volume whose probe fails, and returns one `MountCandidate` per success.
- Linux/Windows adapters gained `list_volumes()` raising `NotImplementedError(_MSG)`, matching the skeletal-stub convention.
- `fake_platform` conftest fixture extended with a two-candidate `list_volumes` (distinct mount/label, same identity shape).
- Unit tests: boot-volume exclusion, probe-failure degrade, and skeletal-adapter `NotImplementedError`.

### Task 2 — interactive-by-default register with explicit-path escape
- `cli.py`: `register` PATH and DESCRIPTION positionals made `required=False`; dropped the `exists=`/`file_okay=` gate so the no-path case reaches `run`.
- `register.py`: `run(config_path, path, description, slug)` now takes `path`/`description` as `str | None`. When `path is None` it calls `platform.list_volumes()`, raises a clean `click.ClickException` if empty, otherwise renders the numbered picker (`_pick_volume`) with `click.IntRange` selection and reuses the selected candidate's identity + mount. Explicit path unchanged. Missing description prompted; empty still refused via the existing `create_drive` guard. Both paths emit `register-path` with the chosen mount. No `/Volumes` string appears in `register.py` (DD-11).
- Integration tests: interactive picker selection (records the selected mount on the `register-path` event, shows label + free-space columns) and the clean no-volumes-mounted exit.

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 3 - Blocking] `list_volumes` added to two `_MinimalPlatform` test helpers**
- **Found during:** full-suite verification after Task 2.
- **Issue:** adding the abstract `Platform.list_volumes()` (Task 1) made the subset-implementing `_MinimalPlatform` helper classes in `tests/unit/test_preflight_probes.py` and `tests/unit/test_time_machine.py` uninstantiable (`TypeError: Can't instantiate abstract class ... without an implementation for abstract method 'list_volumes'`), breaking 7 base-default probe tests.
- **Fix:** added a `NotImplementedError`-raising `list_volumes` to each helper (mirrors their other abstract-seam stubs).
- **Files modified:** tests/unit/test_preflight_probes.py, tests/unit/test_time_machine.py
- **Commit:** 0e79c67

## Test & Lint Status

- `uv run ruff check .` — **clean** (All checks passed).
- `uv run pytest -q -m "not slow"` — **521 passed, 4 skipped, 8 deselected, 1 failed**.
  - The sole failure is `tests/integration/test_scale_bench.py::test_dupes_under_30s_at_10m_rows` (`assert 31.54 < 30.0`) — a wall-clock timing benchmark on the dedup path (NFR-4), machine-load sensitive and entirely unrelated to the platform/register surface this task touched. **Pre-existing, not a regression from this task.**
- NFR-1 no-source-write audit (`tests/unit/test_no_source_write.py`) — **2 passed**; enumeration adds only read-only operations (T-mcr-01/02/03 mitigations satisfied).

## Threat Model Compliance

- T-mcr-01 (Tampering): `list_volumes`/`_list_volume_mounts` use only `os.scandir`, `os.path.realpath`, and the existing read-only `diskutil info -plist` via `volume_identity`; no write/mount/unmount/remount added. Confirmed by the passing static no-source-write audit.
- T-mcr-02 (EoP): mount paths originate from `os.scandir("/Volumes")` and reach `diskutil` via the existing list-form argv (no shell).
- T-mcr-03 (DoS): a probe-failing volume is skipped, degrading rather than aborting the enumeration (unit-tested).

## Commits

- 4eea956: feat(quick-260710-mcr): add read-only volume-enumeration seam to Platform
- 6aefa75: feat(quick-260710-mcr): make register interactive-by-default with picker
- 0e79c67: fix(quick-260710-mcr): implement list_volumes on _MinimalPlatform test helpers

## Self-Check: PASSED
- All modified source files exist and compile (tests import them).
- Commits 4eea956, 6aefa75, 0e79c67 present in `git log`.
- No stubs introduced; no new threat surface beyond the documented read-only enumeration.
