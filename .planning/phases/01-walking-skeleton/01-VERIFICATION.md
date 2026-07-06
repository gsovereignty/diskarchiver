---
phase: 01-walking-skeleton
verified: 2026-07-06T12:00:00Z
status: gaps_found
score: 8/11 must-haves verified
overrides_applied: 0
gaps:
  - truth: "Per-file read errors are recorded (path, errno, offset) and never abort the scan; isolated errors never poison resume (FR-S4, NFR-2)"
    status: failed
    reason: >
      A metadata-read (stat) failure on a source entry is NOT caught anywhere in the walk or the
      pipeline consumer loop. It propagates out of the `walk()` generator as an uncaught OSError,
      aborting the ENTIRE scan (not just the one file) with an unhandled exception. Because the
      failing path is never written to `files.error`, it is never a member of `skip_paths` on the
      next resume attempt, so the re-walk hits the identical failure and aborts again — a permanent
      poison file that blocks that drive from ever reaching a complete/proof-of-completeness state
      (G1). Independently reproduced (not just static review): a synthetic walk over a 3-file
      directory where the alphabetically-first file's `stat()` raises `OSError` aborts with zero
      entries yielded — the two other, perfectly healthy files are never even seen.
    artifacts:
      - path: "src/diskarchiver/scan/walk.py"
        issue: "`_make_entry` (line 158) calls `entry.stat(follow_symlinks=False)` with no try/except; only the directory-descent stat (line 127) is guarded. The regular-file (:138) and symlink (:116) dispatch paths call `_make_entry` unguarded."
      - path: "src/diskarchiver/scan/pipeline.py"
        issue: "`scan_drive`'s `for entry in source:` loop (lines 239-245, and the TTY progressbar loop 234-236) has no try/except around walk iteration — only hash-time OSError (line 163) is caught. A walk-level OSError propagates straight out of `scan_drive`."
      - path: "src/diskarchiver/commands/scan.py"
        issue: "`pipeline.scan_drive(...)` (line 144) is only wrapped in a `finally: writer.close()` (line 156), not a `try/except OSError`; an escaping exception leaves the `scans` row `running` forever and never updates devices/drives, so it is indistinguishable from a machine crash but will re-abort identically on every future resume attempt."
    missing:
      - "Wrap the per-entry `entry.stat()` call in `_make_entry` (and the file/symlink dispatch) in try/except OSError, and record the errno as a WalkEntry field (e.g. an `error: str | None`) so the pipeline can write a durable `files.error` row for a metadata-read failure exactly as it does for a hash-read failure."
      - "Ensure the failing path lands in `skip_paths` on the next resume (i.e. the write must happen and commit before the walk continues) so the same drive does not re-abort on the identical file forever."
      - "Add a regression test exercising a stat()-time failure (not just a chmod-000 open-time failure) to close the gap the reviewer flagged in `tests/integration/test_read_errors.py`."
  - truth: "The scan pipeline never silently loses already-hashed rows or hangs indefinitely when the destination catalog write path fails (NFR-2 completeness/liveness)"
    status: failed
    reason: >
      `CatalogWriter._run` catches `BaseException` around its whole drain loop and stores it in
      `self._error`, then the thread exits — but `self._error` is only ever inspected by `close()`.
      `submit()` performs an unconditional, unbounded-wait `self._queue.put((sql, rows))` with no
      liveness check. Once the writer thread has died (e.g. `SQLITE_FULL`/`SQLITE_IOERR` on the
      destination during a multi-TB campaign — a realistic failure this tool must survive), every
      row already staged in that failed flush is dropped, and once the bounded queue
      (`maxsize=10_000`) fills from further `scan_drive` submissions, every subsequent `submit()`
      call blocks forever with no exception, no timeout, and no operator-visible error. The scan
      hangs indefinitely; `writer.close()` in `commands/scan.py`'s `finally` block is never reached
      because the producer loop that would reach it never returns. Independently reproduced: forcing
      a flush error kills the writer thread silently, and a producer thread issuing further
      `submit()` calls after the queue fills is provably stuck (confirmed with a 3-second join
      timeout — the producer thread does not return).
    artifacts:
      - path: "src/diskarchiver/catalog/writer.py"
        issue: "`submit()` (lines 48-50) does an unconditional blocking `queue.put` with no `self._error`/`is_alive()` check; `_run` (lines 60-86) swallows `BaseException` into `self._error` with no signal (event/flag) that producers can observe."
    missing:
      - "Make writer death fail fast and visibly: e.g. a `threading.Event` set on error, and `submit()` checking `self._error is not None or not self._thread.is_alive()` before/while enqueuing (with a timeout-based `put` loop, not an unconditional blocking one), raising immediately so the caller (`commands/scan.py`) can mark the `scans` row `failed`/`interrupted` with a reason instead of hanging or leaving it misleadingly `running`."
      - "A regression test that forces a flush-time write error and asserts `submit()`/`scan_drive` raises promptly rather than hanging, and that already-hashed rows before the failure are not silently discarded from the operator's view (surfaced as a failed scan, not an indefinite hang)."
  - truth: "SMART tri-state at attach reliably detects a real prefail condition so the drive is gated behind --accept-risk on the supported platform (FR-D5)"
    status: failed
    reason: >
      `commands/attach.py` calls `platform.query_smart(mount_point)` with the `/Volumes/...` mount
      path, but `MacOSPlatform.query_smart` (platform/macos.py) passes that value straight to
      `smartctl --json -H -d <type> <device>`, which requires a block device node
      (`/dev/diskN`/`/dev/rdiskN`), not a mount path. Every `-d` transport probe will fail for a
      mount-path argument, all exceptions are swallowed, and the method falls through to
      `unavailable`. Net effect: on the one platform this milestone fully supports (macOS), the
      FR-D5 "SMART prefail gates scanning" mechanism can never actually observe a real prefail —
      it always reports `unavailable`, regardless of the drive's true SMART status. This degrades
      gracefully (unavailable is never treated as healthy, and the always-available read-error
      monitor remains the primary safety net — the code review rated this a non-critical warning
      for that reason), but it means the specific must-have "at attach ... records ... prefail"
      cannot be demonstrated on real hardware as implemented, which is a real functional gap against
      an explicit, Must-priority, phase-1 requirement (FR-D5).
    artifacts:
      - path: "src/diskarchiver/commands/attach.py"
        issue: "Line 148 calls `platform.query_smart(mount_point)` — passes the mount point, not a resolved device node."
      - path: "src/diskarchiver/platform/macos.py"
        issue: "`query_smart` (lines 123-148) has no logic to resolve a mount point to its backing whole-disk device node before probing."
    missing:
      - "Resolve the backing device node (e.g. via `diskutil info -plist <mount>` → `DeviceNode`/parent whole-disk identifier) before calling `smartctl`, and pass that device node to `query_smart`."
      - "An integration test using a `prefail` smartctl fixture that asserts the gate actually fires end-to-end through `attach`, not just at the `HealthMonitor`/tri-state-interpretation unit level."
human_verification:
  - test: "Run `scan` against two real USB3 SSD drives concurrently and measure sustained throughput"
    expected: "Each drive sustains its own sequential read speed (>=250 MB/s) and the aggregate catalog writer rate is >=5k rows/s (SPEC §15 M0 gate, NFR-3)"
    why_human: "Requires real hardware (DISKARCHIVER_BM_DRIVE1/2); the hardware-marked benchmark (tests/integration/test_throughput_bm.py) is present and skips cleanly without hardware env vars, but was not (and cannot be) executed in this environment."
  - test: "Attach a real drive with a genuine SMART prefail/failing status (or a controlled fault-injection USB enclosure) and confirm the attach flow warns and gates scanning behind --accept-risk"
    expected: "attach prints a prominent prefail warning and scan refuses without --accept-risk"
    why_human: "Requires real SMART-capable hardware; also currently blocked by the FR-D5 device-node gap documented above (query_smart is passed a mount path, not the block device, so this will report `unavailable` even on a genuinely failing real drive until fixed)."
---

# Phase 1: Walking Skeleton Verification Report

**Phase Goal:** Scan real drives read-only into a resumable BLAKE3 catalog, gated by mandatory human
drive identification and drive-health monitoring, with a global status view.
**Verified:** 2026-07-06T12:00:00Z
**Status:** gaps_found
**Re-verification:** No — initial verification

## Goal Achievement

### Observable Truths

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | register→attach (confirm/correct/new)→scan refuses without a confirmed binding; identity contradictions block until resolved (FR-D1/D2/D3/D3a) — ROADMAP SC1 | ✓ VERIFIED | `identity.py` propose_match/detect_contradiction read and correctly rank UUID > fs_signature, reject reused-label-different-UUID; `attach.py` persists `drives.mount_point`+`attached_at` only on confirm, blocks and preserves the prior binding on contradiction; `scan.py` refuses with a clear message when `mount_point` is NULL. `tests/integration/test_attach.py` (7 tests), `tests/integration/test_register.py` (2), `tests/unit/test_identity.py` (10) all pass. |
| 2 | scan walks read-only, BLAKE3-256 hashes every regular file, records path/size/mtime/birthtime + signals, logs per-file read errors without aborting, never writes to source (FR-S1/S2/S4/S5, NFR-1) — ROADMAP SC2 | ✗ FAILED | Hashing/walk fidelity/signals/NFR-1 all hold (see truths 6-9 below), **but** "logs per-file read errors without aborting" is false for metadata-read (stat) failures: independently reproduced an `OSError` from `entry.stat()` aborting the entire walk with zero files processed (see gap #1). |
| 3 | A scan killed with kill -9 at any point resumes without rework or duplicate rows (FR-S3/NFR-2) — ROADMAP SC3 | ✓ VERIFIED | `tests/chaos/test_kill9_resume.py` (marked `slow`) subprocess-kills a scan mid-batch and asserts row-count invariance + independent hash recompute; passes (`1 passed` under `-m slow`). Catalog-as-checkpoint (`ON CONFLICT(drive_id,path) DO UPDATE`, skip_paths from `hash IS NOT NULL OR error IS NOT NULL`) confirmed in `pipeline.py`/`commands/scan.py`. |
| 4 | The scan pipeline never silently loses hashed rows or hangs indefinitely when the destination write path itself fails (broader NFR-2 completeness/liveness, not just kill -9) | ✗ FAILED | Independently reproduced: forcing a `CatalogWriter` flush error kills the writer thread silently; a producer calling `submit()` after the bounded queue fills is provably stuck forever (see gap #2). No test in the suite exercises a destination-write failure. |
| 5 | SMART tri-state at attach: unavailable is never healthy, and a real prefail halts scanning behind --accept-risk (FR-D5) — part of ROADMAP SC4 | ✗ FAILED (partial) | The tri-state interpretation and fail-safe (`unavailable` never treated as healthy) are correctly implemented and unit-tested (`tests/unit/test_health.py`). However `attach.py` calls `query_smart(mount_point)` with a mount path, not a device node, so `smartctl` will error on every `-d` probe against real hardware and the result is always `unavailable` in production — a real prefail can never be observed on macOS as implemented (see gap #3). |
| 6 | A read-error/latency storm halts only the faulting drive; concurrent drives keep scanning; drive flagged suspect (D-12, FR-D5) — part of ROADMAP SC4 | ✓ VERIFIED | `scan/health.py` `HealthMonitor` two-profile (default/optical) state machine correctly implements threshold/waiver logic (12 passing unit tests); `tests/integration/test_health_faultinject.py` (4 tests) confirms per-drive halt + `devices.health='suspect'` + a healthy concurrent drive is unaffected + `--accept-risk` resumes past the fault. |
| 7 | Two real drives sustain ≥250 MB/s each; aggregate writer ≥5k rows/s (NFR-3) — part of ROADMAP SC4 | ? UNCERTAIN (human/hardware needed) | `tests/integration/test_throughput_bm.py` exists, is `hardware`-marked, and skips cleanly (3 skipped) without `DISKARCHIVER_BM_DRIVE1/2` env vars, per design. Cannot be verified without real USB3 hardware in this environment. |
| 8 | `status` shows drives by lifecycle stage/byte counts/health flags (fleet + per-drive, table + `--json`, suspect banner); every mutating op is JSONL-logged AND recorded in `events` (FR-R1/R2) — ROADMAP SC5 | ✓ VERIFIED (with a caveat, see WARN-1) | `commands/status.py` implements both views, `--json`, `BANNER_MARKER` on suspect/unwaived-error; `tests/integration/test_status.py` (5 tests) pass. `events.emit` dual-writes an `events` row + JSONL line inside the caller's transaction; `tests/unit/test_events.py` (3 tests) assert equal counts under normal operation. Caveat: the JSONL append is a plain filesystem write that happens *before* `conn.commit()`, so it is not truly atomic with the SQLite transaction — a crash/failure between `emit()` and the caller's `commit()` would leave an orphan JSONL line while the DB row rolls back (see Anti-Patterns WARN-1). Not severe enough alone to fail this truth; the equal-count invariant holds for every actual code path exercised by the current commands. |
| 9 | NFR-1: no code path writes to a source path (static audit + runtime probe) | ✓ VERIFIED | `tests/unit/test_no_source_write.py` independently confirmed: regex-audits all `src/diskarchiver/**/*.py` for write/append-mode `open`/`.write_text`/`.write_bytes` (0 offenders) AND runs a real `scan_drive` over a fixture tree, asserting byte-for-byte-unchanged file set/sizes/mtimes/sha256 afterward. Both assertions pass; the code reviewer's independent trace of every source-side syscall corroborates this. |
| 10 | FR-D1 free-space capture (`drives.free_bytes` non-NULL after register); FR-D2 auto-suggested, user-editable, unique slug + sticker line | ✓ VERIFIED | `platform/macos.py volume_identity` parses `diskutil info -plist` free space; `commands/register.py` persists `free_bytes`; `tests/unit/test_slug.py` (3 tests, incl. `--slug` override accepted after uniqueness check) and `tests/integration/test_register.py` pass. |
| 11 | `--config <path>` changes which catalog the commands use (D-16/B3) | ✓ VERIFIED | `tests/integration/test_config_override.py` passes; `cli.py` stores the override on `ctx.obj`; all commands load config from it via `open_catalog`. |

**Score:** 8/11 truths verified (3 FAILED / BLOCKER)

### Required Artifacts

| Artifact | Expected | Status | Details |
|----------|----------|--------|---------|
| `src/diskarchiver/scan/walk.py` | Full FR-S1 walk incl. symlink-safe, NFC+raw path, birthtime, flags | ⚠️ VERIFIED but with a critical wiring gap | Fields are captured correctly; `entry.stat()` (line 158) is unguarded — see gap #1 |
| `src/diskarchiver/scan/pipeline.py` | Resumable pipeline: order, skip-finished, new-gen branch, read-error capture | ⚠️ VERIFIED but with a critical wiring gap | Hash-time errors correctly recorded (FR-S4 partially true); walk-time errors are not caught — see gap #1 |
| `src/diskarchiver/catalog/writer.py` | Single writer thread, bounded queue, batched commits | ⚠️ VERIFIED but with a critical wiring gap | Batching/flush logic correct; `submit()`/thread-death interaction is unsafe — see gap #2 |
| `src/diskarchiver/identity.py` | Match proposal + contradiction detection | ✓ VERIFIED | `propose_match`, `detect_contradiction`, `fs_signature` all present and correctly ranked/tested |
| `src/diskarchiver/scan/health.py` | Two-profile monitor + SMART tri-state | ✓ VERIFIED | Correct state machine; SMART tri-state fail-safe correct at this layer |
| `src/diskarchiver/platform/macos.py` | `query_smart` ordered -d probe | ⚠️ VERIFIED but functionally dead in production | Probe logic correct in isolation; called with the wrong argument (mount point, not device node) from `attach.py` — see gap #3 |
| `src/diskarchiver/commands/status.py` | Fleet + per-drive dashboard, table + json, banner | ✓ VERIFIED | All required elements present and tested |
| `src/diskarchiver/events.py` | Dual-write events row + JSONL | ✓ VERIFIED (caveat) | Correct under normal operation; not crash-atomic with the SQL transaction (WARN-1) |
| `tests/unit/test_no_source_write.py` | NFR-1 audit + runtime probe | ✓ VERIFIED | Both proofs present and passing |
| `tests/chaos/test_kill9_resume.py` | kill -9 resume invariance | ✓ VERIFIED | Passes under `-m slow` |

### Key Link Verification

| From | To | Via | Status | Details |
|------|-----|-----|--------|---------|
| `scan.py` | `drives.mount_point` | resolve target from persisted binding, refuse without | ✓ WIRED | Confirmed by reading + `test_attach.py` |
| `commands/attach.py` | `identity.py` | propose_match + detect_contradiction | ✓ WIRED | Confirmed |
| `commands/attach.py` | `platform/base.py query_smart` | SMART-at-attach + waiver | ⚠️ WIRED but with wrong argument | Passes `mount_point` instead of a resolved device node (gap #3) |
| `scan/pipeline.py` | `scan/health.py` | per-read latency/errno fed to monitor | ✓ WIRED | Confirmed by `test_health_faultinject.py` |
| `scan/walk.py` (OSError) | `scan/pipeline.py` error handling | metadata-read failure → durable `files.error` row | ✗ NOT WIRED | No such path exists; OSError propagates uncaught (gap #1) |
| `catalog/writer.py` (thread death) | `commands/scan.py` failure surface | writer error → scans row marked failed/interrupted | ✗ NOT WIRED | `self._error` is only read in `close()`; producers never observe it (gap #2) |
| `events.py emit()` | JSONL sink | append inside the mutating transaction | ⚠️ PARTIAL | Appended before `conn.commit()`, but the filesystem write is not itself part of the SQLite transaction — not truly atomic (WARN-1) |

### Data-Flow Trace (Level 4)

Not applicable in the strict UI sense (this is a CLI/catalog tool, not a rendering component), but the
equivalent trace — "does `status` render real catalog data, not a static stub?" — was checked:
`status.py`'s `_fleet`/`_last_scan`/`_recent_events` all issue live `SELECT`/aggregate queries against
the read-only connection (no hardcoded empty defaults reach the rendered output); `tests/integration/test_status.py`
seeds real rows and asserts they appear. FLOWING.

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
|----------|---------|--------|--------|
| A metadata-read (stat) failure on one file aborts the entire scan (contradicts FR-S4) | Custom repro script wrapping `os.scandir` results so one entry's `.stat()` raises `OSError`, then calling `diskarchiver.scan.walk.walk()` directly | `WALK ABORTED with OSError: [Errno 5] Input/output error` — zero entries yielded, including two healthy sibling files | ✓ CONFIRMS GAP #1 |
| Destination-write failure kills the writer thread and later `submit()` calls hang forever | Custom repro script: `CatalogWriter` against an in-memory sqlite3 conn, force a flush against a nonexistent table, then call `submit()` repeatedly from a second thread with `queue_maxsize=3` | Writer thread died silently (`is_alive() == False`, `self._error` set); a subsequent producer thread issuing `submit()` calls hung and did not return within a 3 s join timeout | ✓ CONFIRMS GAP #2 |
| `query_smart` is called with a mount path, not a device node | `grep -n "query_smart" src/diskarchiver/commands/attach.py` → `platform.query_smart(mount_point)`; `macos.py query_smart(device)` passes `device` straight to `smartctl -d <type> <device>` | Confirmed by static read; `smartctl` requires a `/dev/diskN` node, not `/Volumes/...` | ✓ CONFIRMS GAP #3 |
| Full fast test suite | `uv run pytest -q -m "not slow and not hardware"` | `87 passed, 4 deselected` | ✓ PASS |
| Chaos (kill -9) suite | `uv run pytest -q -m slow` | `1 passed, 90 deselected` | ✓ PASS |
| Hardware/benchmark suite | `uv run pytest -q tests/integration/test_throughput_bm.py` | `3 skipped` (no hardware env vars) | ✓ PASS (skips as designed) |
| Lint | `uv run ruff check` | `All checks passed!` | ✓ PASS |
| Debt markers | `grep -rnE "TBD\|FIXME\|XXX\|TODO\|HACK\|PLACEHOLDER" src/diskarchiver/` | no matches | ✓ PASS |

### Probe Execution

No `scripts/*/tests/probe-*.sh` convention is used by this project; PLAN/SUMMARY files reference pytest
markers (`slow`/`hardware`/`benchmark`) as the verification mechanism instead, all of which were executed
directly above (Behavioral Spot-Checks). N/A — no separate probe harness to run.

### Requirements Coverage

| Requirement | Source Plan(s) | Description | Status | Evidence |
|---|---|---|---|---|
| FR-D1 | 01-01, 01-02, 01-03 | Volume identity incl. free space + mandatory physical description | ✓ SATISFIED | `volume_identity` captures free_bytes; register refuses empty description |
| FR-D2 | 01-02 | Permanent, user-editable slug + printed sticker | ✓ SATISFIED | `test_slug.py` |
| FR-D3 | 01-03 | Propose best match; human confirm/correct/new; never silent | ✓ SATISFIED | `identity.py` + `test_attach.py` |
| FR-D3a | 01-02, 01-03 | Persisted binding gates scan; contradiction blocks without overwrite | ✓ SATISFIED | `test_attach.py` contradiction-blocks case |
| FR-D5 | 01-04 | SMART tri-state at attach + two-profile read-error/latency monitor | ✗ BLOCKED (partial) | Read-error monitor fully works; SMART-at-attach is functionally dead on macOS (gap #3) |
| FR-S1 | 01-02, 01-05 | Full walk field capture, symlink-safe | ✓ SATISFIED (mechanism), ✗ undermined by gap #1's abort-on-stat-error | `test_scan_fixture.py`; walk.py |
| FR-S2 | 01-02 | BLAKE3-256 full-content hash, no shortcuts | ✓ SATISFIED | `hasher.py update_mmap`, independent digest match in tests |
| FR-S3 | 01-06 | Resumable scans, no rework/dup rows | ✓ SATISFIED (kill-9 case) | `test_kill9_resume.py` |
| FR-S4 | 01-06 | Per-file read errors recorded, never abort scan | ✗ BLOCKED | Gap #1 — metadata-read errors DO abort the scan and are not recorded |
| FR-S5 | 01-05 | Inline MIME/EXIF/encoding signals | ✓ SATISFIED | `test_signals.py` |
| FR-R1 | 01-07 | Status: lifecycle, bytes, health flags | ✓ SATISFIED | `test_status.py` |
| FR-R2 | 01-01, 01-03, 01-07 | Dual-write events row + JSONL, reconstructible audit trail | ✓ SATISFIED (caveat WARN-1) | `test_events.py`; not fully crash-atomic |
| NFR-1 | 01-01, 01-06 | No source-write code path | ✓ SATISFIED | `test_no_source_write.py`, independently confirmed |
| NFR-2 | 01-06 | Resumability everywhere, no data loss/dup work | ✗ BLOCKED (partial) | Kill-9 case verified; destination-write-failure case (gap #2) is NOT resumable/safe — hangs + drops rows |
| NFR-3 | 01-07 | Throughput ≥250 MB/s, ≥5k rows/s writer, 2-drive concurrent | ? NEEDS HUMAN | Hardware-gated benchmark exists and skips cleanly; not runnable here |
| NFR-9 (Could/optional) | 01-06 | caffeinate sleep-inhibit | ✓ SATISFIED (bonus, non-blocking) | `macos.py inhibit_sleep` |

No orphaned requirements: all 15 Must/Should IDs assigned to Phase 1 in REQUIREMENTS.md (`FR-D1, FR-D2,
FR-D3, FR-D3a, FR-D5, FR-S1, FR-S2, FR-S3, FR-S4, FR-S5, FR-R1, FR-R2, NFR-1, NFR-2, NFR-3`) are declared
across the seven plans' `requirements:` frontmatter; the Could-priority `NFR-9` is also covered (bonus).

### Anti-Patterns Found

| File | Line | Pattern | Severity | Impact |
|------|------|---------|----------|--------|
| `src/diskarchiver/scan/walk.py` | 158 | Uncaught `entry.stat()` | 🛑 Blocker | Aborts entire scan on one metadata-read failure; poisons resume (gap #1) |
| `src/diskarchiver/catalog/writer.py` | 48-50, 60-86 | Silent thread death + unconditional blocking `queue.put` | 🛑 Blocker | Silent data loss + indefinite hang on destination write failure (gap #2) |
| `src/diskarchiver/commands/attach.py` | 148 | `query_smart(mount_point)` — wrong argument type | ⚠️ Warning | FR-D5 SMART prefail gate is dead on the sole supported platform (gap #3) |
| `src/diskarchiver/commands/scan.py` | 161-165 | `bytes_hashed` overwritten (not accumulated) from resumed-portion counter only | ⚠️ Warning | After any kill-9 resume, `scans.bytes_hashed` undercounts total bytes processed for that generation — a completeness *metric* inaccuracy (per-file `files.hash` rows remain the actual proof, so G1 is not defeated, but the displayed/reported number is wrong) |
| `src/diskarchiver/events.py` | 96-105 | JSONL append happens before `conn.commit()` but is not part of the SQLite transaction | ⚠️ Warning | A crash or later-statement failure between `emit()` and the caller's `commit()` leaves an orphan JSONL line while the DB row rolls back — the module's own docstring ("neither half can be committed without the other") slightly overstates the guarantee |
| `src/diskarchiver/commands/scan.py` | 141-157 | Writer flush errors propagate as a raw exception, not a `click.ClickException`; `scans` row is left `running` | ⚠️ Warning | Indistinguishable from a clean kill -9 on next inspection; masks a real destination failure (compounds gap #2) |
| `src/diskarchiver/scan/health.py` / `config.py` | 138-152 / 34 | `exclude_correctable_retries` config key documented but never read | ℹ️ Info | Dead config knob; no functional impact in M0 defaults |

No `TBD`/`FIXME`/`XXX`/`TODO`/`HACK`/`PLACEHOLDER` markers found in any file under `src/diskarchiver/`.

### Human Verification Required

### 1. Two-drive concurrent throughput (NFR-3, SPEC §15 M0 gate)

**Test:** Run `uv run pytest -m hardware tests/integration/test_throughput_bm.py` (or the manual
procedure in `01-VALIDATION.md`) against two real USB3 SSDs with `DISKARCHIVER_BM_DRIVE1/2` set.
**Expected:** Each drive sustains ≥250 MB/s; aggregate catalog writer rate ≥5k rows/s; two drives
scanning concurrently do not starve each other.
**Why human:** Requires physical USB3 hardware not available in this environment; the benchmark is
correctly hardware-gated and skips cleanly without it.

### 2. Real SMART prefail detection at attach (FR-D5)

**Test:** Attach a drive with a genuine SMART prefail/failing status.
**Expected:** `attach` warns prominently and gates scanning behind `--accept-risk`.
**Why human:** Requires real SMART-capable hardware AND is currently blocked by gap #3 (`query_smart`
is passed a mount point, not a device node) — expect this to currently report `unavailable` even on a
genuinely failing drive until the device-node resolution fix lands.

### Gaps Summary

Two BLOCKER-level correctness gaps, both independently reproduced (not just taken from the prior code
review's static analysis), directly undermine the phase goal's promise of a **resumable** catalog and
the FR-S4 promise that isolated errors are **recorded, never abort**:

1. **Gap #1 (walk-time metadata errors abort the whole scan and poison resume).** The exact failure
   mode this milestone exists to survive — a decades-old, partially-failing drive throwing an I/O
   error on a directory-entry `stat()` — currently kills the entire scan process and can never be
   retried past that file, because the failure is never durably recorded. This defeats G1
   (completeness-with-proof): a drive that hits this can never be proven complete or safely retired.

2. **Gap #2 (destination write failures silently drop rows and hang the pipeline forever).** A
   transient destination error (full disk, I/O error on the archive destination) kills the single
   catalog writer thread without surfacing anything to the operator; the scan then hangs indefinitely
   the next time its internal queue fills, silently discarding already-hashed work. There is no
   timeout, no exception, and no path to `writer.close()` being reached to even report the failure.

3. **Gap #3 (SMART-at-attach is functionally dead on macOS).** Lower severity — the system fails safe
   (an `unavailable` SMART result is never treated as healthy, and the always-available read-error
   monitor remains the primary safety net) — but the specific FR-D5 must-have "queries SMART and
   records... prefail" cannot be demonstrated on real hardware as currently wired, because `attach.py`
   passes a mount point where `smartctl` requires a device node.

All three gaps are scoped entirely within Phase 1's own plans (01-04 and 01-06); no later milestone
phase addresses walk error-handling, writer resilience, or macOS device-node resolution, so none of
these are deferrable — they are closable within this phase.

Additional non-blocking WARNING-level findings (bytes_hashed undercounting after resume, JSONL
audit-trail not being fully crash-atomic with the SQL commit, writer failures surfacing as raw
tracebacks) are listed above for visibility but do not by themselves change the overall verdict.

---

_Verified: 2026-07-06T12:00:00Z_
_Verifier: Claude (gsd-verifier)_
