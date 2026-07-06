---
phase: 01-walking-skeleton
verified: 2026-07-06T23:15:00Z
status: human_needed
score: 13/14 must-haves verified (1 uncertain — hardware-gated)
overrides_applied: 0
re_verification:
  previous_status: human_needed
  previous_score: 10/11
  gaps_closed:
    - "WR-02 (01-REVIEW.md): scans.errors/files_seen undercounted on a resumed generation instead of matching committed files-table truth — closed by Plan 01-11 Task 1"
    - "WR-03 (01-REVIEW.md): an unreadable directory (scandir EACCES or directory-stat failure) vanished with zero durable trace instead of yielding a files.error row — closed by Plan 01-11 Task 2"
  gaps_remaining: []
  regressions: []
---

# Phase 1: Walking Skeleton Verification Report

**Phase Goal:** Scan real drives read-only into a resumable BLAKE3 catalog, gated by mandatory human
drive identification and drive-health monitoring, with a global status view.
**Verified:** 2026-07-06T23:15:00Z
**Status:** human_needed
**Re-verification:** Yes — third pass, after gap-closure Plan 01-11 closed the two non-blocking
G1-completeness WARNINGs (WR-02, WR-03) surfaced by the fresh code review in the second pass
(01-REVIEW.md). The second pass had already confirmed the three original BLOCKER gaps closed and
found no failing must-haves; WR-02/WR-03 were WARNINGs the developer elected to close proactively
before declaring Phase 1 done.

## Re-verification Summary (Pass 3)

The second verification pass (`human_needed`, 10/11 truths verified, the 11th hardware-gated) surfaced
two new non-blocking WARNING findings in a fresh code review of the gap-closure diff: WR-02 (resume
undercounts `scans.errors`/`files_seen` against committed truth) and WR-03 (an unreadable directory
subtree vanishes with zero durable trace). Neither defeated a stated phase must-have at the time, but
both were genuine threats to the project's core value G1 (completeness with proof). The developer
elected to close both; Plan 01-11 did so in two tasks.

This pass independently verified BOTH fixes hold — not by trusting `01-11-SUMMARY.md` or re-running
only the plan's own new tests, but by:

1. Reading the current source directly (`commands/scan.py`, `scan/walk.py`).
2. Writing two from-scratch, standalone repro scripts (outside any existing test file, with
   deliberately different scenario shapes than the plan's own tests — 2 error files/6 healthy
   files/3 generations for WR-02, and a real chmod-000 directory PLUS a stubbed stat-failing
   directory dirent for WR-03) and running them fresh against the current code.
3. Running the full fast + slow test suites, ruff, and a repo-hygiene/debt-marker sweep.
4. Confirming the two new commits (`bc22dca`, `c7f2eeb`) exist in git history and match their
   claimed diffs.
5. Independently reproducing the ONE new minor WARNING surfaced by the second code review pass
   (`01-REVIEW-gap.md` WR-01 — an unreadable scan *root* yields an empty-path `files` row) to confirm
   it is real, non-crashing, and non-blocking as claimed.

All checks passed. No regressions found anywhere in the phase.

## Goal Achievement

### Observable Truths

**Truths 1–11 are the ROADMAP/phase-wide must-haves, unchanged in identity from the second pass.
Truths 12–14 are the gap-closure-specific must-haves from `01-11-PLAN.md`'s frontmatter (WR-02/WR-03),
verified fresh in this pass.**

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | register→attach (confirm/correct/new)→scan refuses without a confirmed binding; identity contradictions block until resolved (FR-D1/D2/D3/D3a) — ROADMAP SC1 | ✓ VERIFIED | Unchanged. `tests/integration/test_attach.py` (7 tests) pass in the fresh full-suite run. |
| 2 | scan walks read-only, BLAKE3-256 hashes every regular file, records path/size/mtime/birthtime + signals, logs per-file read errors without aborting, never writes to source (FR-S1/S2/S4/S5, NFR-1) — ROADMAP SC2 | ✓ VERIFIED | Unchanged from pass 2 (GAP #1 closure). `tests/integration/test_read_errors.py` now has 4 tests (2 file-level + 2 new directory-level from Plan 01-11) — all pass. |
| 3 | A scan killed with kill -9 at any point resumes without rework or duplicate rows (FR-S3/NFR-2) — ROADMAP SC3 | ✓ VERIFIED | `tests/chaos/test_kill9_resume.py` (marked `slow`) re-run fresh: `1 passed, 101 deselected`. Plan 01-11 explicitly did not broaden the resume predicate (confirmed by source read of `commands/scan.py`'s unchanged `hash IS NOT NULL OR error IS NOT NULL` skip-path query) — SC3 untouched. |
| 4 | The scan pipeline never silently loses hashed rows or hangs indefinitely when the destination write path itself fails (broader NFR-2 completeness/liveness) | ✓ VERIFIED | Unchanged from pass 2 (GAP #2 closure). `tests/integration/test_writer_failure.py` (2 tests) pass. |
| 5 | SMART tri-state at attach: unavailable is never healthy, and a real prefail halts scanning behind --accept-risk (FR-D5) — part of ROADMAP SC4 | ✓ VERIFIED (mechanism) | Unchanged from pass 2 (GAP #3 closure). `tests/integration/test_smart_gate.py` (5 tests) pass. Real-hardware confirmation remains a separate human-verification item (unchanged). |
| 6 | A read-error/latency storm halts only the faulting drive; concurrent drives keep scanning; drive flagged suspect (D-12, FR-D5) — part of ROADMAP SC4 | ✓ VERIFIED | `tests/integration/test_health_faultinject.py` (4 tests) pass; unaffected by Plan 01-11. |
| 7 | Two real drives sustain ≥250 MB/s each; aggregate writer ≥5k rows/s (NFR-3) — part of ROADMAP SC4 | ? UNCERTAIN (human/hardware needed) | Unchanged. `tests/integration/test_throughput_bm.py` is `hardware`-marked and skips cleanly without `DISKARCHIVER_BM_DRIVE1/2`. Not verifiable without real USB3 hardware in this environment. |
| 8 | `status` shows drives by lifecycle stage/byte counts/health flags (fleet + per-drive, table + `--json`, suspect banner); every mutating op is JSONL-logged AND recorded in `events` (FR-R1/R2) — ROADMAP SC5 | ✓ VERIFIED (unchanged caveat, see WARN-1) | `status.py`/`events.py` not touched by Plan 01-11; `tests/integration/test_status.py` (5 tests) and `tests/unit/test_events.py` (3 tests) pass fresh. Pre-existing JSONL/SQLite non-atomicity caveat unchanged (WARNING, not a blocker). |
| 9 | NFR-1: no code path writes to a source path (static audit + runtime probe) | ✓ VERIFIED | `tests/unit/test_no_source_write.py` passes fresh. Plan 01-11's own threat model (T-11-03) explicitly constrains the new directory-error paths to read-only operations; source re-read of `scan/walk.py` confirms no `open(...,'w'/'a')` was introduced, and the new error paths never descend the failed directory. |
| 10 | FR-D1 free-space capture (`drives.free_bytes` non-NULL after register); FR-D2 auto-suggested, user-editable, unique slug + sticker line | ✓ VERIFIED | Unaffected; `tests/unit/test_slug.py` and `tests/integration/test_register.py` pass. |
| 11 | `--config <path>` changes which catalog the commands use (D-16/B3) | ✓ VERIFIED | Unaffected; `tests/integration/test_config_override.py` passes. |
| 12 | (WR-02, 01-11) After a RESUMED generation completes, `scans.errors` equals the committed `COUNT(*) files WHERE error IS NOT NULL` and `scans.files_seen` equals committed `COUNT(*) files` — not the this-run tally that undercounts prior-run errors skipped on resume (FR-R1/NFR-2/G1) | ✓ VERIFIED | Source read of `commands/scan.py:216-227`: a single committed-truth query (`SUM(size) FILTER…, COUNT(*), COUNT(*) FILTER (WHERE error IS NOT NULL)`) drives the `scans` UPDATE, the `scan` event, the `health-halt` event, and both summary strings — `stats.errors`/`stats.files_seen` are no longer read anywhere in the terminal block. **Independently reproduced** with a from-scratch script using a DIFFERENT scenario than the plan's own test (2 chmod-000 error files + 6 healthy files, THREE consecutive resumed generations of the same `scan_id`): `scans.errors=2` and `scans.files_seen=8` held correctly across all 3 generations, matching committed `files`-table truth exactly, even though the in-memory this-run tally would have been 0 on generations 2 and 3. `tests/integration/test_resume_error_tally.py` (1 test) also passes. |
| 13 | (WR-03, 01-11) An unreadable directory (`os.scandir` EACCES) and a directory whose `stat()` fails each produce a durable `files.error` row (errno + "directory unreadable") instead of silently vanishing (FR-S4/FR-S1/NFR-2/G1) | ✓ VERIFIED | Source read of `scan/walk.py:108-131` (scandir guard) and `:149-171` (directory-stat guard): both `except OSError as exc:` branches now `yield` an error-bearing `WalkEntry` (`is_regular=False`, `size=0`, `error` containing "directory unreadable") before `return`/`continue`; neither descends. **Independently reproduced** with a from-scratch script (not reusing `test_read_errors.py` fixtures) calling `walk.walk()` directly: (a) a real chmod-000 subdirectory produced a `locked_dir` entry with `error="errno=13: Permission denied (directory unreadable)"` while both healthy siblings (`a_ok.txt`, `z_ok.txt`) were yielded error-free; (b) a stubbed `DirEntry` whose `.stat()` raises `EACCES` produced a `statfail_dir` error entry while `sibling.txt` was yielded error-free. `tests/integration/test_read_errors.py` (2 new directory-level tests, 4 total) also pass. |
| 14 | (WR-03, 01-11) The new directory-error path never aborts the walk, never writes to or descends the source, and the recorded directory error is a resume/reconciliation member (`error IS NOT NULL`) so a still-unreadable subtree is re-affirmed on resume rather than silently dropped (NFR-1/NFR-2/G1) | ✓ VERIFIED | Confirmed by the same independent repro (#13): the walk did not raise/abort in either case, both healthy siblings were still yielded, and `pipeline.py` (unchanged) writes ANY `entry.error is not None` row as a durable `files.error` row that satisfies the existing resume-skip predicate `hash IS NOT NULL OR error IS NOT NULL`. Confirmed via the end-to-end CLI repro below (root-unreadable case) that the row is written and `status='complete'` with `errors=1` — no crash, no silent loss. |

**Score:** 13/14 truths verified, 1 uncertain (hardware-gated) — **0 FAILED**

### Independent Re-repro Evidence (Pass 3)

Two from-scratch repro scripts were written and run in this session, deliberately structured
differently from the plan's own new tests to avoid merely re-running the same assertions:

1. **WR-02 (resume-undercount):** A standalone script registers/attaches a synthetic tree with 2
   chmod-000 error files and 6 healthy files (different counts than `test_resume_error_tally.py`'s
   1-error/4-healthy shape), scans it (generation 1: `scans.errors=2`), then forces the scan row back
   to `status='running'` and re-scans it TWICE MORE (generations 2 and 3, not just one resume as the
   plan's test does). Result: `scans.errors=2`, `scans.files_seen=8` held correctly across all three
   generations and matched `COUNT(*) files WHERE error IS NOT NULL`/`COUNT(*) files` exactly, and the
   `scan` audit event's `detail.errors` also equalled 2 each time — confirming the fix is not an
   artifact of a single-resume test case.
2. **WR-03 (directory vanish):** A standalone script calls `diskarchiver.scan.walk.walk()` directly
   (bypassing the CLI/pipeline entirely) against (a) a real chmod-000 subdirectory containing a file,
   and (b) a stubbed `DirEntry` whose `.stat()` raises `EACCES`. Both produced a durable error-bearing
   `WalkEntry` (`error` containing "directory unreadable") with healthy siblings unaffected — the
   directory no longer vanishes with zero trace.
3. **01-REVIEW-gap.md WR-01 spot-check (new minor finding, non-blocking):** Confirmed independently
   that an unreadable scan *root* (not a nested directory) yields a `files` row with `path=''` and a
   populated `error` field, via both a direct `walk()` call and a full CLI `register`→`attach`→`scan`
   round-trip. The CLI round-trip exits 0, prints `"Scanned 'rootbad': 1 files seen, 0 bytes hashed, 1
   errors."`, and the `scans` row shows `status='complete', files_seen=1, errors=1` — it does NOT
   crash and does NOT silently report a false "complete over zero files." This matches the code
   review's characterization exactly: "strictly better than the pre-fix behavior," a cosmetic
   degenerate-path record, not a completeness or correctness defect. See assessment below.

### Required Artifacts

| Artifact | Expected | Status | Details |
|----------|----------|--------|---------|
| `src/diskarchiver/commands/scan.py` | Terminal completeness tallies (`bytes_hashed`/`files_seen`/`errors`) ALL derived from one committed-truth query, used consistently at every report site (WR-02) | ✓ VERIFIED | scan.py:216-227 (single query with `FILTER` aggregates), used at scan.py:224-226 (UPDATE), :239-245 (health-halt event), :252-262 (scan event), :267-278 (both summary strings); confirmed by source read + independent repro |
| `src/diskarchiver/scan/walk.py` | Both directory-level `OSError` paths (`os.scandir` EACCES, directory-`stat` failure) yield an error-bearing `WalkEntry` (WR-03) | ✓ VERIFIED | walk.py:108-131 (scandir guard), :149-171 (directory-stat guard); both yield before return/continue; confirmed by source read + independent repro |
| `tests/integration/test_resume_error_tally.py` | Resume regression: committed-truth tally survives a resumed generation | ✓ VERIFIED | 1 test, passes; independently corroborated by a differently-shaped repro (3 generations, 2 errors) |
| `tests/integration/test_read_errors.py` | Regression: unreadable directory + stat-failing directory each record a durable error | ✓ VERIFIED | 4 tests total (2 pre-existing file-level + 2 new directory-level), all pass; independently corroborated by a standalone `walk()`-level repro |
| Commits `bc22dca` (WR-02), `c7f2eeb` (WR-03) | Exist in git history, match claimed diffs | ✓ VERIFIED | `git show --stat` on both confirms file lists and diff sizes matching `01-11-SUMMARY.md`'s claims |

### Key Link Verification

| From | To | Via | Status | Details |
|------|-----|-----|--------|---------|
| `commands/scan.py` committed-truth query | `scans` row + both audit events + operator summary | single-source-of-truth locals (`bytes_hashed`, `files_seen`, `errors`) | ✓ WIRED (was PARTIAL — `errors`/`files_seen` previously read `stats.*`) | Confirmed by source read: no terminal report site reads `stats.errors`/`stats.files_seen` anymore |
| `scan/walk.py` directory `OSError` paths | `scan/pipeline.py` `_handle` error branch | error-bearing `WalkEntry` flows through the existing `if entry.error is not None` branch (no pipeline change) | ✓ WIRED (was NOT WIRED — silent `return`/`continue`) | Confirmed unchanged `pipeline.py` correctly consumes non-regular error entries; independent repro shows the durable row is written end-to-end via the CLI |
| directory `files.error` row | `commands/scan.py` resume `skip_paths` | satisfies existing `hash IS NOT NULL OR error IS NOT NULL` predicate | ✓ WIRED | Confirmed by source read (predicate unchanged) — the resume predicate was deliberately NOT broadened per Plan 01-11's explicit decision, preserving SC3 |
| All other Phase 1 key links (attach→scan gate, writer death→interrupted, SMART resolve→query_smart, pipeline→health monitor, events→JSONL) | — | — | ✓ WIRED (unchanged) | Re-confirmed via fresh full-suite pass; no regression |

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
|----------|---------|--------|--------|
| Resumed-generation error tally matches committed truth across 3 generations, 2 error files (independent shape) | Custom repro script | `scans.errors=2`, `files_seen=8` held across gens 1–3, matching `files` table exactly | ✓ PASS |
| Unreadable directory (real chmod-000) yields a durable error entry, siblings unaffected | Custom repro script (direct `walk()` call) | `locked_dir` entry carries `error`; `a_ok.txt`/`z_ok.txt` error-free | ✓ PASS |
| Stat-failing directory dirent (stub) yields a durable error entry, siblings unaffected | Custom repro script (direct `walk()` call) | `statfail_dir` entry carries `error`; `sibling.txt` error-free | ✓ PASS |
| Unreadable scan ROOT does not crash the CLI and is durably recorded (01-REVIEW-gap.md WR-01 spot-check) | Full CLI round-trip against a chmod-000 root | exit 0; `status='complete', files_seen=1, errors=1`; `files` row `path='', error=<set>` | ✓ PASS (confirms the finding's own non-blocking characterization) |
| Full fast test suite | `uv run pytest -q -m "not slow and not hardware"` | `98 passed, 4 deselected` | ✓ PASS |
| Chaos (kill -9) suite | `uv run pytest -q -m slow` | `1 passed, 101 deselected` | ✓ PASS |
| Lint | `uv run ruff check src/diskarchiver/ tests/` | `All checks passed!` | ✓ PASS |
| Debt markers | `grep -rnE "TBD\|FIXME\|XXX\|TODO\|HACK\|PLACEHOLDER" src/diskarchiver/` | no matches | ✓ PASS |
| Commit provenance | `git show --stat bc22dca c7f2eeb` | both commits exist, diffs match SUMMARY claims | ✓ PASS |
| Repo hygiene | `git status --short` | only pre-existing unrelated untracked files (`SPEC.md`, `config/`, `research/`) plus this VERIFICATION.md update | ✓ PASS |

### Probe Execution

No `scripts/*/tests/probe-*.sh` convention is used by this project (unchanged from prior passes); pytest
markers (`slow`/`hardware`) plus the independent repro scripts above are the verification mechanism.
N/A — no separate probe harness to run.

### Requirements Coverage

| Requirement | Source Plan(s) | Description | Status | Evidence |
|---|---|---|---|---|
| FR-D1 | 01-01, 01-02, 01-03 | Volume identity incl. free space + mandatory physical description | ✓ SATISFIED | Unchanged |
| FR-D2 | 01-02 | Permanent, user-editable slug + printed sticker | ✓ SATISFIED | Unchanged |
| FR-D3 | 01-03 | Propose best match; human confirm/correct/new; never silent | ✓ SATISFIED | Unchanged |
| FR-D3a | 01-02, 01-03 | Persisted binding gates scan; contradiction blocks without overwrite | ✓ SATISFIED | Unchanged |
| FR-D5 | 01-04, 01-10 | SMART tri-state at attach + two-profile read-error/latency monitor | ✓ SATISFIED (mechanism) | Unchanged since pass 2; real-hardware confirmation remains a human-verification item |
| FR-S1 | 01-02, 01-05, 01-08, 01-11 | Full walk field capture, symlink-safe, directory-level errors now durable too | ✓ SATISFIED (strengthened) | Plan 01-11 extends the file-level completeness guarantee to directories (WR-03 closed) |
| FR-S2 | 01-02 | BLAKE3-256 full-content hash, no shortcuts | ✓ SATISFIED | Unchanged |
| FR-S3 | 01-06 | Resumable scans, no rework/dup rows | ✓ SATISFIED | Unchanged; resume predicate untouched by Plan 01-11 (confirmed by source read + kill-9 suite green) |
| FR-S4 | 01-06, 01-08, 01-11 | Per-file AND now per-directory read errors recorded, never abort scan | ✓ SATISFIED (strengthened) | Plan 01-11 closes the file-vs-directory asymmetry (WR-03) |
| FR-S5 | 01-05 | Inline MIME/EXIF/encoding signals | ✓ SATISFIED | Unchanged |
| FR-R1 | 01-01, 01-03, 01-07, 01-09, 01-11 | Status: lifecycle, bytes, health flags; terminal tallies now committed-truth accurate after resume | ✓ SATISFIED (strengthened) | Plan 01-11 closes the resume-undercount of the reported `errors`/`files_seen` tallies (WR-02) |
| FR-R2 | 01-01, 01-03, 01-07, 01-09 | Dual-write events row + JSONL, reconstructible audit trail | ✓ SATISFIED (caveat WARN-1, unchanged) | Unaffected by Plan 01-11 |
| NFR-1 | 01-01, 01-06 | No source-write code path | ✓ SATISFIED | Re-confirmed clean; Plan 01-11's own threat model (T-11-03) constrains the new directory-error paths to read-only, non-descending operations |
| NFR-2 | 01-06, 01-08, 01-09, 01-11 | Resumability everywhere, no data loss/dup work, no silent completeness gaps | ✓ SATISFIED (strengthened) | Plan 01-11 closes both remaining completeness-accuracy holes (WR-02 tally accuracy, WR-03 directory-level silent loss) |
| NFR-3 | 01-07 | Throughput ≥250 MB/s, ≥5k rows/s writer, 2-drive concurrent | ? NEEDS HUMAN | Unchanged — hardware-gated, not runnable here |
| NFR-9 (Could/optional) | 01-06 | caffeinate sleep-inhibit | ✓ SATISFIED (bonus, non-blocking) | Unchanged |

No orphaned requirements: all 15 Must/Should IDs assigned to Phase 1 in `REQUIREMENTS.md` are declared
across the plans' `requirements:` frontmatter (cross-checked directly, including Plan 01-11's
`[FR-S4, FR-S1, FR-R1, NFR-2]` — all four are already members of the original 15, so no new IDs were
introduced and none are missing).

### Anti-Patterns Found

| File | Line | Pattern | Severity | Impact |
|------|------|---------|----------|--------|
| `src/diskarchiver/scan/walk.py` | 158 (historic) | Uncaught `entry.stat()` — GAP #1 | ✓ RESOLVED (Plan 01-08) | — |
| `src/diskarchiver/catalog/writer.py` | 48-50, 60-86 (historic) | Silent thread death + unconditional blocking `queue.put` — GAP #2 | ✓ RESOLVED (Plan 01-09) | — |
| `src/diskarchiver/commands/attach.py` | 148 (historic) | `query_smart(mount_point)` wrong argument type — GAP #3 | ✓ RESOLVED (Plan 01-10) | — |
| `src/diskarchiver/commands/scan.py` | 202-227 (historic) | `scans.errors`/`files_seen` resume-undercount — WR-02 | ✓ RESOLVED (Plan 01-11 Task 1) | Independently re-confirmed this pass |
| `src/diskarchiver/scan/walk.py` | 108-114, 131-135 (historic) | Unreadable directory silently vanished — WR-03 | ✓ RESOLVED (Plan 01-11 Task 2) | Independently re-confirmed this pass |
| `src/diskarchiver/commands/scan.py` | 161-200 | (still open — WR-01, 01-REVIEW.md) `except Exception as exc:` labels ANY escaping error as a "destination catalog write" failure | ⚠️ Warning (not in this round's scope) | Misdiagnosis risk on an unrelated bug; does not affect the resumability guarantee's correctness (row still left `interrupted`, never `running`). Not addressed by Plan 01-11 (out of its declared scope — WR-02/WR-03 only) |
| `src/diskarchiver/scan/walk.py` | 119 | (NEW — 01-REVIEW-gap.md WR-01) An unreadable scan ROOT yields a `files` row with an empty path (`path=''`) | ⚠️ Warning (assessed below — non-blocking) | Independently reproduced: does not crash, does not silently report false completeness; a degenerate but durable record. Cosmetic follow-up recommended, not a G1 defect |
| `src/diskarchiver/platform/base.py`/`macos.py`/`commands/attach.py` | various | (still open — WR-04, 01-REVIEW.md) `query_smart` type signature drift (`str` vs `str \| None`) | ℹ️ Info | Unaddressed, not in this round's scope; behavior correct, annotation stale |
| `src/diskarchiver/commands/attach.py` | 111, 153 | (still open — WR-05, 01-REVIEW.md) `diskutil info -plist` invoked twice per attach | ℹ️ Info | Unaddressed, not in this round's scope; redundant subprocess only |
| `src/diskarchiver/commands/scan.py` | 270 | (NEW — 01-REVIEW-gap.md IN-01) "files seen before halt" wording now reports whole-generation count, not this-run | ℹ️ Info | Cosmetic wording drift only |
| `src/diskarchiver/scan/walk.py` | 169 | (NEW — 01-REVIEW-gap.md IN-02) Directory-stat failure reuses the "(directory unreadable)" marker though the failure is a metadata-read, not a listing failure | ℹ️ Info | Cosmetic message-precision issue only |
| `src/diskarchiver/platform/macos.py` | 41 | (still open — IN-01, 01-REVIEW.md) `_DEV_NODE_RE` permits physically-impossible repeated slice suffixes | ℹ️ Info | Harmless, unaddressed |
| `src/diskarchiver/catalog/writer.py` | 77-84, 104-105 | (still open — IN-02, 01-REVIEW.md) Same captured exception instance re-raised from multiple sites | ℹ️ Info | Minor traceback-clarity issue, unaddressed |
| `src/diskarchiver/scan/health.py`/`config.py` | 138-152/34 | (pre-existing) `exclude_correctable_retries` config key documented but never read | ℹ️ Info | Dead config knob; no functional impact in M0 |

No `TBD`/`FIXME`/`XXX`/`TODO`/`HACK`/`PLACEHOLDER` markers found anywhere under `src/diskarchiver/`
(re-confirmed fresh in this pass).

**Assessment of the remaining open WARNING (01-REVIEW-gap.md WR-01 — empty-path root row) against the
phase goal, per explicit request:**

This finding does NOT fail any must-have. It was independently reproduced (see Behavioral Spot-Checks):
an unreadable scan root produces a `files` row with `path=''` carrying the errno and "directory
unreadable" marker, the CLI exits 0, and the `scans` row correctly reports `status='complete',
files_seen=1, errors=1` — it neither crashes nor silently reports false completeness over zero files
(the exact G1 hole WR-03 targeted, and which this degenerate case still avoids). It is strictly an
improvement over the pre-Plan-01-08/01-11 behavior. The empty-path record is a cosmetic degenerate case
that downstream G1 reconciliation tooling (Phase 6, FR-V3) should give a non-empty sentinel path for
clarity, but it is not a completeness or correctness defect today. Recommend picking it up alongside
the other still-open cosmetic WARNINGs (WR-01/WR-04/WR-05 from 01-REVIEW.md, IN-01/IN-02 from
01-REVIEW-gap.md) in a future low-priority polish pass — none of these block Phase 1's gate.

### Human Verification Required

### 1. Two-drive concurrent throughput (NFR-3, SPEC §15 M0 gate)

**Test:** Run `uv run pytest -m hardware tests/integration/test_throughput_bm.py` (or the manual
procedure in `01-VALIDATION.md`) against two real USB3 SSDs with `DISKARCHIVER_BM_DRIVE1/2` set.
**Expected:** Each drive sustains ≥250 MB/s; aggregate catalog writer rate ≥5k rows/s; two drives
scanning concurrently do not starve each other.
**Why human:** Requires physical USB3 hardware not available in this environment; unchanged since the
first verification pass, not addressed or affected by any gap-closure plan including 01-11.

### 2. Real SMART prefail detection at attach (FR-D5)

**Test:** Attach a drive with a genuine SMART prefail/failing status.
**Expected:** `attach` resolves the drive's backing `/dev/diskN` node, warns prominently, flags the
device `suspect`, and `scan` refuses without `--accept-risk`.
**Why human:** Requires real SMART-capable hardware. The underlying code-level blocker (gap #3 —
`query_smart` receiving a mount path) was fixed by Plan 01-10 and proven end-to-end against a fixture;
only the physical-hardware confirmation step remains, which cannot be performed in this environment.
Unaffected by Plan 01-11.

Both items are tracked in `01-HUMAN-UAT.md` (2 pending, 0 passed/issues/blocked) — unchanged from the
second pass; Plan 01-11's scope (WR-02/WR-03) did not touch either hardware-gated area.

### Gaps Summary

**No BLOCKER-level gaps remain, and no code-checkable must-have is FAILED.** All 3 original
BLOCKER/partial gaps (closed in passes 1→2 by Plans 01-08/01-09/01-10) remain closed with no
regression. The two non-blocking G1-completeness WARNINGs surfaced by the second pass's code review
(WR-02, WR-03) were explicitly elected for closure by the developer and are now independently
confirmed closed by this pass — not merely by trusting `01-11-SUMMARY.md`, but by direct source
reading, two from-scratch repro scripts using deliberately different scenario shapes than the plan's
own tests, commit-provenance verification, and a full fresh test-suite run (98 passed fast, 1 passed
slow, 0 failures).

The status remains `human_needed` — not `passed` — solely because the same 2 human-verification items
from the first and second passes remain: both require real, physical hardware not available in this
environment (two-drive ≥250 MB/s throughput, NFR-3; real-hardware SMART prefail confirmation, FR-D5).
Neither is a code gap; the FR-D5 code-level blocker is fixed and fixture-proven. This is the correct
and expected terminal state per the task's explicit acceptance criterion: "a `human_needed` status is
expected and acceptable if the ONLY remaining items are those two hardware-gated tests AND all
code-checkable must-haves pass with 0 failures" — which is exactly the state confirmed here (13/14
code-checkable-or-mechanism-verified truths pass; the 14th is the hardware-gated NFR-3 item).

One new non-blocking WARNING (01-REVIEW-gap.md WR-01 — empty-path root row) was assessed against the
phase goal per the task's explicit request: it does not fail any must-have (independently confirmed:
no crash, no false-completeness report, a strict improvement over pre-fix behavior) and is recommended
as a future low-priority cosmetic follow-up alongside the other still-open, out-of-scope WARNINGs
(WR-01/WR-04/WR-05 from `01-REVIEW.md`) — none of which were in Plan 01-11's declared scope (WR-02/WR-03
only) and none of which block this phase's gate.

---

_Verified: 2026-07-06T23:15:00Z_
_Verifier: Claude (gsd-verifier)_
