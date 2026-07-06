---
phase: 01-walking-skeleton
plan: 02
subsystem: scan-pipeline
tags: [python, blake3, os-scandir, click, sqlite, wal, single-writer, cli, tdd]

# Dependency graph
requires:
  - "01-01: WAL SQLite catalog (§10 M0 schema, UNIQUE(drive_id, path), free_bytes/mount_point/attached_at columns), single-writer CatalogWriter, config.load() + --config, events.emit(), Platform ABC + macOS adapter"
provides:
  - "scan.hasher.hash_file — BLAKE3-256 via update_mmap, multithread at/above the configured 8 MiB cutoff (FR-S2)"
  - "scan.walk.walk — os.scandir(follow_symlinks=False) byte-lex-ordered read-only walk, NFC path + raw bytes, symlink-safe, non-regular nodes skipped (FR-S1)"
  - "scan.pipeline.scan_drive — reader-walk -> hash -> single CatalogWriter, idempotent ON CONFLICT(drive_id,path) upsert, ScanStats (FR-S1/S2)"
  - "Four wired CLI verbs (commands.register/attach/scan/status) delegated from cli.py via the --config override"
  - "register: FR-D1 identity incl free_bytes (B2) + slug auto-suggest/override with uniqueness (D-03/B4) + sticker (D-04)"
  - "attach: persisted mount_point+attached_at binding (B1) that scan resolves against (FR-D3a groundwork)"
  - "GREEN end-to-end skeleton (register -> attach -> scan -> status, real blake3 hash into WAL catalog)"
affects: [01-03, 01-04, 01-05, 01-06, 01-07]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Reader-walk -> hash -> single-writer pipeline (§11.1): pipeline never opens a write connection; funnels rows through the one CatalogWriter (Pattern 1)"
    - "Commands are plain run(config_path, ...) functions returning output lines; cli.py echoes and maps errors to click.ClickException (non-zero exit)"
    - "Platform resolved lazily at call time (diskarchiver.platform.get_platform()) so the OS adapter is swappable and test-monkeypatchable"
    - "Deterministic byte-lexicographic walk order (sort on os.fsencode(name)) so a resume re-walk is stable (D-13 groundwork)"

key-files:
  created:
    - src/diskarchiver/scan/__init__.py
    - src/diskarchiver/scan/hasher.py
    - src/diskarchiver/scan/walk.py
    - src/diskarchiver/scan/pipeline.py
    - src/diskarchiver/commands/__init__.py
    - src/diskarchiver/commands/register.py
    - src/diskarchiver/commands/attach.py
    - src/diskarchiver/commands/scan.py
    - src/diskarchiver/commands/status.py
    - tests/unit/test_scan.py
    - tests/unit/test_slug.py
    - tests/integration/test_config_override.py
  modified:
    - src/diskarchiver/cli.py

key-decisions:
  - "blake3.AUTO is a class attribute (blake3.blake3.AUTO == -1), NOT a module attribute; update_mmap sets threading via the constructor (max_threads=), the method takes only the path"
  - "The single-writer discipline is preserved in scan by committing the scans row before writer.start() and never touching the shared connection from the main thread while the writer thread owns it (walk/hash only put onto the queue)"
  - "device.slug and drive.slug share one value in M0 (one device = one volume); scan resolves the drive by that slug and then by its persisted mount_point"
  - "cli.py (not in files_modified) was edited to dispatch the four verbs to commands.* — necessary to turn the e2e GREEN (Rule 3 blocking); logic lives in commands/*, cli.py stays a thin echo/exit adapter"

patterns-established:
  - "hash_file digest verified against an independent BLAKE3 recompute in tests (mmap == streamed update)"
  - "Non-regular filesystem nodes (fifo/socket/device) are skipped entirely; symlinks are recorded with FLAG_SYMLINK but never traversed (Pitfall 5)"

requirements-completed: [FR-D1, FR-D2, FR-S1, FR-S2, FR-R1, NFR-1]

# Metrics
duration: ~20min
completed: 2026-07-06
---

# Phase 1 Plan 02: Thin Scan Pipeline + Wired Commands Summary

**A read-only os.scandir walk -> BLAKE3-256 (update_mmap, >8 MiB multithread cutoff) -> single-writer WAL upsert pipeline, plus the four wired CLI verbs (slug auto-suggest/override, free-space capture, persisted attach binding resolved by scan, --config end-to-end) that turn the walking-skeleton e2e GREEN.**

## Performance

- **Duration:** ~20 min
- **Completed:** 2026-07-06
- **Tasks:** 2
- **Files:** 12 created, 1 modified

## Accomplishments

- **Thin scan pipeline (Task 1, TDD):** `scan/hasher.py` hashes full content with `blake3.update_mmap`, choosing the multithreaded path at/above the configured 8 MiB cutoff and single-thread below (FR-S2); `scan/walk.py` does an `os.scandir(follow_symlinks=False)` recursive walk in deterministic **byte-lexicographic** order, recording the NFC path (+ raw bytes when they differ, G-4), size, mtime, and adapter-supplied birthtime, flagging symlinks (`FLAG_SYMLINK`) without traversing them and skipping fifos/sockets/device nodes (FR-S1); `scan/pipeline.py` wires reader-walk -> hash -> the single `CatalogWriter` with an idempotent `ON CONFLICT(drive_id, path) DO UPDATE` upsert and returns `ScanStats`. No write-open of any source path exists anywhere in `scan/` (NFR-1).
- **Four wired verbs (Task 2) -> GREEN e2e:** `register` captures full FR-D1 identity **including free space** (B2), auto-suggests a slug from label + media class and accepts a `--slug` override, validating uniqueness against `devices.slug` in both cases (D-03/B4), and prints a one-line sticker suggestion (D-04); `attach --confirm <slug>` attempts a best-effort RO remount (recording `enforced_by`, R-OQ3) and **persists** the `mount_point` + `attached_at` binding (B1); `scan <slug>` resolves its target **only** from that persisted binding and refuses without one (FR-D3a groundwork), then runs the pipeline through the single writer and completes a `scans` row; `status` renders a plain aligned table with lifecycle status + hashed byte count (D-05, FR-R1).
- **`--config` exercised end-to-end (D-16/B3):** every verb loads its catalog/config from the CLI `--config` override; `test_config_override.py` proves a non-default catalog is used and the working-dir default is never created.
- **Verification:** full suite `uv run pytest -m "not slow and not hardware"` = **30 passed**; the skeleton e2e is GREEN (≥1 `files` row with `hash IS NOT NULL`); ruff clean. Also smoke-tested with the **real** macOS adapter against a live mount point — register/attach/scan/status all exit 0 with a hashed row and non-NULL `free_bytes`.

## Task Commits

1. **Task 1 (RED): failing scan pipeline tests** — `8609343` (test)
2. **Task 1 (GREEN): thin scan pipeline (walk + blake3 + single writer)** — `a0eea0d` (feat)
3. **Task 2: wire register/attach/scan/status -> e2e GREEN** — `523e773` (feat)

**Plan metadata:** (this docs commit)

## Files Created/Modified

- `src/diskarchiver/scan/{__init__,hasher,walk,pipeline}.py` — the read-only scan pipeline
- `src/diskarchiver/commands/{__init__,register,attach,scan,status}.py` — verb implementations + shared helpers (open_catalog, slugify, uniqueness)
- `src/diskarchiver/cli.py` — replaced the RED NotImplementedError stubs with thin dispatch to `commands.*` (echo + ClickException)
- `tests/unit/test_scan.py` — hash/walk/pipeline unit + integration checks (Task 1 RED->GREEN)
- `tests/unit/test_slug.py` — slug auto-suggest, `--slug` override accepted after uniqueness, duplicate rejected
- `tests/integration/test_config_override.py` — `--config` selects a non-default catalog end-to-end

## Decisions Made

- `blake3.AUTO` lives on the hasher class (`blake3.blake3.AUTO`, value `-1`), not the module; `update_mmap(path)` takes only the path and threading is set via the constructor. The Plan/RESEARCH example (`blake3.update_mmap(path, max_threads=AUTO)`) was adapted to the real 1.0.9 API.
- Single-writer safety in `scan`: the `scans` row is inserted+committed **before** `writer.start()`, and the main thread only walks/hashes and enqueues while the writer thread owns the connection — no concurrent connection use despite `check_same_thread=False`.
- `devices.slug` and `drives.slug` carry the same value in M0 (one device = one volume); `scan <slug>` resolves the drive by slug then reads its persisted `mount_point`.

## Deviations from Plan

### Auto-fixed / necessary adjustments

**1. [Rule 3 - Blocking] Edited `cli.py` (not listed in `files_modified`)**
- **Found during:** Task 2
- **Issue:** The e2e invokes `diskarchiver.cli.main`; its four verbs were RED stubs raising `NotImplementedError`. Turning the e2e GREEN is impossible without dispatching them.
- **Fix:** Replaced each stub body with a thin call into `commands.*` (`_echo(impl.run(ctx.obj[CONFIG_OBJ_KEY], ...))`). All logic lives in `commands/`; `cli.py` stays a thin adapter.
- **Files modified:** `src/diskarchiver/cli.py`
- **Commit:** `523e773`

**2. [Rule 3 - Blocking] blake3 API mismatch vs the RESEARCH/Plan example**
- **Found during:** Task 1
- **Issue:** `blake3.AUTO` does not exist at module level (AttributeError); `update_mmap` accepts no `max_threads` kwarg.
- **Fix:** Used `blake3.blake3.AUTO` in the constructor; `update_mmap(path)` for the read. Digest equivalence verified against an independent recompute.
- **Files modified:** `src/diskarchiver/scan/hasher.py`
- **Commit:** `a0eea0d`

**3. [In-scope cleanup] Reworded a `pipeline.py` docstring**
- **Found during:** Task 1 verification
- **Issue:** The docstring literally contained `open(..., 'w'/'a')`, which tripped the acceptance grep `grep -REc "open\([^,]*, *['\"][wa]"` (wants 0 in `scan/`).
- **Fix:** Reworded to "No source path is ever opened for writing"; grep now returns 0 across `scan/` and `commands/`. Two ruff E501 line-length nits were also fixed inline before their owning commits.

## Issues Encountered

- Running the plan's manual verification command against an arbitrary temp directory fails at `diskutil info -plist` — expected, because a plain subdirectory is not a volume mount point. The automated e2e injects the fake platform for this reason; a follow-up smoke test with the **real** macOS adapter against a live mount point (`/` bound to a small fixture) passed all four verbs (register/attach/scan/status rc=0, 1 file hashed, `free_bytes` non-NULL). No code defect.
- On the sealed macOS system volume, `diskutil` reports `FreeSpace: 0`, so `free_bytes` is `0` (still non-NULL, satisfying B2). A real removable drive reports true free space.

## Threat Surface Notes

- No new trust boundaries beyond the plan's `<threat_model>`. T-02-01 (no source write): grep for a write-open returns 0 across `scan/` and `commands/`; the walk/hash path is memory-mapped read only. T-02-02 (wrong-drive resolution): `scan` resolves its path solely from the persisted `drives.mount_point` and refuses without a binding. T-02-03 (SQL injection): all command/pipeline SQL is parameterized with `?` (slugs, paths, hashes never interpolated). T-02-04 (RO-mount): best-effort, `enforced_by` recorded, warn-and-proceed. T-02-05 (repudiation): register/attach/scan each emit an `events` row.

## Next Phase Readiness

- Plan 01-03 can add the interactive attach confirm + identity-contradiction blocking on top of the persisted binding; Plan 01-05 fills `path_raw` depth, MIME/EXIF signals, and full flags; resume skip-already-hashed (D-13/D-14) builds on the idempotent upsert and stable byte-lex walk order already in place.

## Self-Check: PASSED

- All 12 created files + 1 modified file verified present on disk.
- All three task commits verified in `git log`: `8609343`, `a0eea0d`, `523e773`.
- Plan verification: 30 tests pass (`-m "not slow and not hardware"`); skeleton e2e GREEN; ruff clean; write-open grep = 0 across `scan/` and `commands/`; real-adapter smoke test all rc=0.

---
*Phase: 01-walking-skeleton*
*Completed: 2026-07-06*
