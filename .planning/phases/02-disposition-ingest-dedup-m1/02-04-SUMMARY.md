---
phase: 02-disposition-ingest-dedup-m1
plan: 4
subsystem: disposition
tags: [disposition, keep-dominance, junk-filter, backup-tree, fnmatch, sqlite, tdd]

# Dependency graph
requires:
  - phase: 02-01
    provides: "migration 002 §10 schema — objects, classifications, tree_instances tables + v_unaccounted"
  - phase: 02-02
    provides: "config.load_rule_pack TOML loader + config/junk.toml FR-S6 seed"
provides:
  - "disposition/ package (pure/catalog-only Tier-1 engine)"
  - "FR-S6 junk-pattern matcher + AppleDouble junk-if-sibling rule"
  - "G-11 >=2-marker backup-tree gate (is_backup_tree_root) + scoped os/cache patterns"
  - "FR-C9 skip-reason vocabulary + directory-granularity classifier (classify_directory)"
  - "keep-dominance object-verdict composition with sensitive + Time Machine force-keep overrides"
  - "one proposed stage='disposition' tier='rule' classifications row per object (SC1)"
affects: [02-05, 02-06, 02-07, 02-10, 02-13, retirement-proof]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Pure config-driven classifier (mirrors scan/signals.py): injected rulepack dict, no OS/DB"
    - "Verdicts in Python, composition in a static parameterized SQL constant over a TEMP table"
    - "Race-free single-conn/single-writer choreography: all conn reads before any writer.submit"

key-files:
  created:
    - src/diskarchiver/disposition/__init__.py
    - src/diskarchiver/disposition/junk.py
    - src/diskarchiver/disposition/rules.py
    - tests/unit/test_junk.py
    - tests/unit/test_disposition.py
  modified: []

key-decisions:
  - "Backup-tree candidate roots = drive root + every directory prefix, gated by >=2 markers; detecting fewer trees only ever keeps more (G1-safe)"
  - "compose backfills objects rows (INSERT OR IGNORE) so the classifications FK holds and SC1 coverage is guaranteed even before another pass populates objects"
  - "DELETE stale disposition-rule rows before the upsert so a changed verdict never accretes a second row (idempotent, one row/object)"
  - "reason_precedence order os < application < installer < cache < junk < empty (deterministic)"

patterns-established:
  - "Pattern: file-level junk (skip:junk) is resolved per-sighting and layered over the directory verdict, never as a directory verdict (D2-05)"
  - "Pattern: absolute G1 rescues (sensitive, Time Machine) live as CASE branches in the keep-dominance SQL, inert until 02-06/02-07 populate the flags"

requirements-completed: [FR-C9, FR-S6]

# Metrics
duration: ~35min
completed: 2026-07-07
---

# Phase 2 Plan 4: Tier-1 Disposition Engine Summary

**Deterministic directory-granularity keep/skip engine: FR-S6 junk auto-filter + a >=2-marker G-11 backup-tree gate that protects buried user data, composed to one keep-dominance disposition per object with sensitive/Time-Machine force-keep overrides — pure, catalog-only, zero new dependencies.**

## Performance

- **Duration:** ~35 min
- **Tasks:** 3 of 3 (all TDD: RED → GREEN)
- **Files created:** 5 (2 modules, 1 package init, 2 test modules)

## Accomplishments
- `disposition/junk.py` — FR-S6 `match_junk_always` (fnmatch families incl. multi-segment markers like `.m2/repository`), the `appledouble_verdict` junk-if-sibling rule (orphan `._*` defaults keep), and the G-11 gate: `is_backup_tree_root` fires only on **≥2 `backup_root_markers`**, `match_backup_tree_pattern` maps confirmed-tree paths to `os`/`cache` (never `application`/`installer`).
- `disposition/rules.py` — the closed FR-C9 vocabulary with a `skip()` `ValueError` guard, deterministic `reason_precedence`, the pure `classify_directory` (backup-tree → skip; empty → skip:empty; else keep), and `compose_object_dispositions` running global keep-dominance in a static parameterized `KEEP_DOMINANCE_SQL` with the sensitive (`o.sensitive=1`) and Time Machine (`tree_instances.kind='backup:time-machine'`) rescue branches.
- G1 tail-risk proven by `test_backup_tree_scope`: a `Documents/` subtree inside a confirmed backup tree is retained, and a single-marker root is never skipped.

## Task Commits

Each task was committed atomically (TDD test → feat):

1. **Task 1: junk engine + AppleDouble + ≥2-marker gate** — `27361c3` (test RED), `d0f27dc` (feat GREEN)
2. **Task 2: FR-C9 vocabulary + directory classifier** — `b605ff0` (test RED), `005af30` (feat GREEN)
3. **Task 3: keep-dominance composition + overrides** — `8b3451d` (test RED), `e5e56bc` (feat GREEN)

## Files Created/Modified
- `src/diskarchiver/disposition/__init__.py` — package docstring (guarded/idempotent creation).
- `src/diskarchiver/disposition/junk.py` — FR-S6 junk matcher, AppleDouble sibling rule, G-11 backup-tree gate (199 lines, no OS/DB imports).
- `src/diskarchiver/disposition/rules.py` — vocabulary, `classify_directory`, `sighting_verdict`, `compose_object_dispositions`, `KEEP_DOMINANCE_SQL` (402 lines).
- `tests/unit/test_junk.py` — 11 tests incl. `test_backup_tree_scope`.
- `tests/unit/test_disposition.py` — 17 tests (vocab/precedence/classifier + keep-dominance/junk-invisible/sensitive/TM/idempotent/coverage).

## Verification

- Primary gate `uv run pytest tests/unit/test_junk.py tests/unit/test_disposition.py -x`: **28 passed**.
- Full quick suite `uv run pytest -m "not slow and not hardware and not benchmark" -x`: **156 passed, 4 deselected** (no M0 regression).
- `uv run ruff check src/diskarchiver/disposition/`: clean.
- ASVS V5 grep `grep -nE "f\"|\.format\(|%|\+ *path|\+ *hash" rules.py`: **no matches** (parameterized only; `KEEP_DOMINANCE_SQL` is a static constant).
- Override hooks present: `grep -c backup:time-machine rules.py` = 3, `grep -c o.sensitive rules.py` = 2.
- junk.py purity: `grep -c` of os/subprocess/sqlite3 imports = **0**.

## Deviations from Plan

### Auto-added critical functionality

**1. [Rule 2 - Missing critical functionality] objects-row backfill for FK + SC1 coverage**
- **Found during:** Task 3.
- **Issue:** `classifications.hash REFERENCES objects(hash)` (FK, `foreign_keys=ON`) and the keep-dominance `JOIN objects` mean any target hash lacking an `objects` row would (a) violate the FK on write and (b) be dropped from the verdict set — breaking SC1 "every object gets a row". Population of `objects` is not owned by this plan.
- **Fix:** `compose_object_dispositions` runs `INSERT OR IGNORE INTO objects(hash,size,state)` for every sighted target hash before the keep-dominance read. `OR IGNORE` preserves any pre-set `sensitive` flag, so the D2-04 override is unaffected.
- **Files modified:** `src/diskarchiver/disposition/rules.py`.
- **Commit:** `e5e56bc`.

**2. [Rule 2 - Correctness] DELETE-then-upsert for one-row-per-object**
- **Found during:** Task 3.
- **Issue:** `source` participates in the classifications PK; if an object's disposition *kind* changes across runs (e.g. skip:os → keep flips the source token), a pure ON-CONFLICT upsert would leave the stale row and accrete a second.
- **Fix:** submit a `DELETE ... stage='disposition' tier='rule'` for the target hashes before the upsert (writer preserves submission order within a flush), guaranteeing exactly one disposition row per object. ON CONFLICT retained as belt-and-suspenders.
- **Commit:** `e5e56bc`.

### Design choices within plan latitude
- **Backup-tree root detection:** candidate roots = the drive root plus every observed directory prefix, each gated by `is_backup_tree_root` (≥2 markers). This detects drive-root and nested backups at any depth while remaining G1-safe (missing a tree only keeps more). Per-drive context (paths + directory file-name sets) is computed so a backup tree on one drive never affects a same-path directory on another (keep-dominance is global; per-sighting verdicts are per-drive).
- **compose performance:** the candidate-root scan is O(dirs × files) per drive — acceptable for M1 unit scope and the campaign's I/O-bound envelope; not tuned for the 50M-file ceiling here.

## Authentication Gates
None.

## Known Stubs
None. `application`/`installer` reasons exist in the vocabulary but are intentionally NOT auto-assigned in M1 (D2-03, Tier-2/M2) — documented in the module and SPEC §8.5, not a stub. The sensitive/TM override branches are intentionally inert until 02-06/02-07 populate `objects.sensitive` and the Time Machine `tree_instances` rows; they are proven functional via force-set test fixtures.

## Threat Flags
None. This plan introduces no new network endpoints, auth paths, or trust-boundary schema. It consumes untrusted source-derived path bytes into fnmatch/glob matching (pure, no injection) and into SQL exclusively via bound parameters (ASVS V5); the four `mitigate` dispositions in the plan's threat register (T-02-04-01 backup-tree gate, -02 keep-dominance, -03 overrides, -04 parameterized SQL, -05 vocabulary guard) are all implemented and test-proven.

## Self-Check: PASSED
- Files exist: junk.py, rules.py, __init__.py, test_junk.py, test_disposition.py — all present.
- Commits exist: 27361c3, d0f27dc, b605ff0, 005af30, 8b3451d, e5e56bc — all in git log.
