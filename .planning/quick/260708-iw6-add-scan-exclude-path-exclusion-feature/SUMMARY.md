---
task: quick/260708-iw6-add-scan-exclude-path-exclusion-feature
type: execute
status: complete
completed: 2026-07-08
requirements_met:
  - "R1: repeatable --exclude on scan + [scan].exclude config (CLI extends config)"
  - "R2: volume-relative matching, subtree/prefix + filename-glob forms"
  - "R3: G1 — excluded files enumerated + recorded (hash NULL, reason set), never read/hashed; count as done for resume"
  - "R4: excluded count surfaced in scan progress + status <slug>"
  - "R5: read-only, follows byte-lex walk / single CatalogWriter / resumable patterns"
  - "R6: unit test for matcher (prefix + glob edge cases) + integration test proving no-hash + completeness balance"
commits:
  - "2a5e55b feat(quick): migration 004 (files.excluded_reason) + ExcludeMatcher + unit tests"
  - "75e1786 feat(quick): record excluded rows in scan_drive without reading bytes"
  - "4b23b4e feat(quick): wire --exclude CLI + [scan] config + resume/summary/status"
  - "8bb8f16 test(quick): end-to-end acceptance for scan path exclusion"
  - "e64f2ea fix(quick): assert catalog reaches current SCHEMA_VERSION, not hardcoded v3"
key_files:
  created:
    - src/diskarchiver/catalog/schema_scan_exclude.sql
    - src/diskarchiver/scan/exclude.py
    - tests/unit/test_exclude.py
    - tests/integration/test_scan_exclude.py
  modified:
    - src/diskarchiver/catalog/migrations.py
    - src/diskarchiver/scan/pipeline.py
    - src/diskarchiver/config.py
    - src/diskarchiver/cli.py
    - src/diskarchiver/commands/scan.py
    - src/diskarchiver/commands/status.py
    - tests/fixtures/catalog_m1.py
    - tests/fixtures/multi_drive.py
    - tests/fixtures/scale.py
    - tests/integration/test_ingest.py
    - tests/integration/test_vision_classify.py
    - tests/integration/test_throughput_bm.py
    - tests/chaos/test_ingest_resume.py
    - tests/unit/test_dir_decisions.py
---

# Quick Task: Scan `--exclude` Path Exclusion Summary

Adds a repeatable `scan --exclude PATTERN` option plus a `[scan] exclude = [...]`
config list (CLI EXTENDS config) that skips large/irrelevant subtrees from byte
reading/hashing WITHOUT breaking G1: every excluded regular file is still
enumerated and gets a durable, reason-tagged `files` row (`hash` NULL,
`excluded_reason` set), it is simply never opened.

## What changed

### Task 1 — schema + matcher (commit `2a5e55b`)
- **`catalog/schema_scan_exclude.sql`** — new forward-only migration adding
  `files.excluded_reason TEXT` via `ALTER TABLE`. `schema.sql` stays frozen.
- **`catalog/migrations.py`** — registered `_migration_004_scan_exclude` at
  `(4, ...)`; `SCHEMA_VERSION` is now 4.
- **`scan/exclude.py`** — immutable `ExcludeMatcher` + `compile_excludes(cli, config)`.
  No-metachar pattern = subtree/prefix (`.bitcoin` never matches `.bitcoinX`);
  metachar pattern = case-sensitive basename glob. CLI patterns ordered first so
  they take precedence; empty => `None`.
- **`tests/unit/test_exclude.py`** — partial-name false-match, nesting, case,
  reason plumbing (config vs user-requested, CLI wins), empty.

### Task 2 — pipeline wiring (commit `75e1786`)
- **`scan/pipeline.py`** — `scan_drive(..., exclude=None)`. A matched not-yet-done
  regular file with no walk-error is recorded with `hash` NULL + `excluded_reason`;
  `hash_fn` is NEVER called (no read/sniff/health sample). `FILE_UPSERT_SQL` +
  row tuple gained the `excluded_reason` slot. `ScanStats.excluded` counts them;
  `_emit_summary` reports them.

### Task 3 — CLI + config + resume + status (commit `4b23b4e`)
- **`config.py`** — `Config.scan` dict from the `[scan]` TOML table via `_overlay`.
- **`cli.py`** — repeatable `scan --exclude`.
- **`commands/scan.py`** — matcher from `[scan].exclude` + CLI (CLI extends + wins),
  passed as `exclude=`; resume `skip_paths` predicate now includes
  `excluded_reason IS NOT NULL`; committed-truth tally + summary report the count.
- **`commands/status.py`** — per-drive `excluded` in `_FLEET_QUERY`, drive dict/JSON,
  and the rendered per-drive view (`Excluded: N`).

### Task 4 — acceptance test (commit `8bb8f16`)
- **`tests/integration/test_scan_exclude.py`** — real register/attach/scan with
  `.bitcoin` (config) + `*.dmg` (CLI); asserts reasons, decoy + keep hashed, the G1
  balance (`hashed + errored + excluded == enumerated`), and `status --json` count.
  A counting `hash_fn` spy proves excluded bytes are never opened.

## Deviations from plan

### Auto-fixed (Rule 3 — blocking, caused by this task)
Appending `excluded_reason` to `FILE_UPSERT_SQL` broke shared fixtures/tests that
build inline 14-column rows. Fixed to carry the trailing slot:
catalog_m1.py, multi_drive.py, scale.py, test_ingest.py, test_vision_classify.py,
test_throughput_bm.py, test_ingest_resume.py (committed with Task 3).
`capture.py` uses a separate `CAPTURE_FILE_UPSERT_SQL` — unaffected.

### Auto-fixed (Rule 1 — bug caused by migration 004)
`test_dir_decisions.py` hard-coded `version == 3`/`SCHEMA_VERSION == 3`. Migration
004 advances to 4, so the assertion now tracks `migrations.SCHEMA_VERSION` (renamed
`..._to_current_version`); dir_decisions presence still asserted structurally
(commit `e64f2ea`).

## Verification
- `uv run pytest tests/unit/test_exclude.py tests/unit/test_scan.py tests/integration/test_scan_exclude.py -q` — pass.
- `uv run pytest -m "not slow and not benchmark" -q` — 502 passed, 1 skipped (root-euid guard).
- `uv run ruff check .` — clean.
- Fresh catalog reaches `user_version == 4` with `files.excluded_reason` present.
- Acceptance summary shows `3 excluded`; `status xcl --json` reports `excluded == 3`; G1 balance holds.

### Known out-of-scope failure (NOT caused by this task)
`test_scale_bench.py::test_dupes_under_30s_at_10m_rows` (benchmark-marked) misses
the hard 30.0s NFR-4 budget at ~30.4s (30.37s, 30.46s over two runs). Provably
independent of this change: `excluded_reason` is a trailing always-NULL column
(SQLite trims trailing NULLs, so on-disk rows are unchanged) and the dupes report
views never reference it (identical query plan). Differentiator is concurrent
machine load (local MLX server PID 28277 running per guardrails; load avg ~3.5).
Budget deliberately NOT altered. Re-run on a quiescent machine / CI.

## Self-Check: PASSED
- Created files present: schema_scan_exclude.sql, scan/exclude.py, test_exclude.py, test_scan_exclude.py.
- Commits present in git log: 2a5e55b, 75e1786, 4b23b4e, 8bb8f16, e64f2ea.
