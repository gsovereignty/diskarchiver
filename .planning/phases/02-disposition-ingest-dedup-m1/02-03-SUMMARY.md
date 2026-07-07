---
phase: 02-disposition-ingest-dedup-m1
plan: 03
subsystem: test-harness
tags: [fixtures, dedup, sensitive, scale, preflight, cas, nfr-4, nfr-13]
requires:
  - "migration 002 (schema_m1: objects/tree_instances/classifications/views) — 02-01"
  - "M0 catalog (db.connect, migrations.apply, FILE_UPSERT_SQL, files/devices/drives/scans)"
provides:
  - "tests/fixtures package: multi_drive / scale / sensitive_corpus generators"
  - "conftest fixtures: multi_drive_catalog, cas_dest, mock_preflight_platform"
  - "one canonical cross-drive-dupe corpus for 02-04/05/14/15 dedup+disposition tests"
  - "benchmark-gated 10M/4M scale generator for the NFR-4/NFR-13 benchmarks (02-15)"
  - "labelled secret-free sensitive skeleton for 02-06 recall test"
affects:
  - "tests/conftest.py (additive fixtures only; M0 fixtures untouched)"
tech-stack:
  added: "none (stdlib sqlite3/pathlib/dataclasses/ast/base64/json + approved blake3)"
  patterns: "single-writer executemany(FILE_UPSERT_SQL); lazy fixture imports; duck-typed platform"
key-files:
  created:
    - tests/fixtures/__init__.py
    - tests/fixtures/multi_drive.py
    - tests/fixtures/scale.py
    - tests/fixtures/sensitive_corpus.py
    - tests/integration/test_fixtures_smoke.py
  modified:
    - tests/conftest.py
decisions:
  - "cross_drive_dupe_hashes computed from produced rows so it matches the catalog GROUP BY exactly"
  - "non-shared corpus content is slug-tagged so only the intended shared files recur (exact dupe set)"
  - "scale generator uses synthetic hashes (no bytes on disk) → fast even at 10M rows"
  - "10M/4M literals kept out of scale.py entirely (docstring says 10M/4M) so the grep guard is 0"
  - "sensitive decoys written but excluded from the returned SensitiveItem list (all returned force-keep)"
metrics:
  duration: "~15 min"
  tasks: 3
  files: 6
  completed: 2026-07-07
---

# Phase 2 Plan 03: Shared Integration Fixtures Summary

Authored the Phase-2 (M1) shared test harness — deterministic synthetic corpora
plus destination/preflight fixtures — that every later disposition/CAS/dedup plan
and the two scale benchmarks consume from one canonical corpus. Test groundwork
only; no production code. Unblocks NFR-4/NFR-13 benchmarks and the CAS/dedup/
disposition integration tests in Waves 3–5.

## What was built

- **`tests/fixtures/multi_drive.py`** — `generate_multi_drive(conn, tmp_root, n_drives=3)`
  materializes ≥3 real on-disk source trees under the tmp root and their matching
  catalog `files`/`objects` rows via a single `executemany(FILE_UPSERT_SQL, batch)`
  (single-writer discipline, no second connection). Each tree carries byte-identical
  **shared content across all drives** (real BLAKE3 hashes ⇒ cross-drive dupes),
  per-drive unique files, a **junk tree** (`.DS_Store`/`Thumbs.db`/`desktop.ini`/`._x`
  AppleDouble), an **OS/app-data tree** (`Windows/System32/…` + a MetaMask
  extension-id dir), and an **ad-hoc backup tree** (`Backup of old PC/` with ≥2
  backup-root markers) holding a **buried `My Documents/`** with real user files —
  the G-11 case. Returns a frozen `GeneratedCatalog`/`GeneratedDrive` descriptor
  whose `cross_drive_dupe_hashes` is computed from the produced rows so it matches
  the catalog's `GROUP BY hash HAVING COUNT(DISTINCT drive_id) > 1` exactly.
  `seed_drive()` mirrors the M0 `_fresh_catalog` device/drive/scan seeding.
- **`tests/fixtures/scale.py`** — `generate_scale_catalog(conn, n_files, n_unique,
  n_drives=10, analyze=False)` bulk-inserts synthetic-hash rows in 5000-row batches
  with periodic commits and a controlled duplicate factor (`hash = (i % n_unique)`),
  then populates `objects`; optional `ANALYZE` + `PRAGMA optimize` for NFR-4 realism.
  No disk writes (hashes synthetic). Factory only — the 10M/4M invocation belongs
  to `@pytest.mark.benchmark` tests (02-15).
- **`tests/fixtures/sensitive_corpus.py`** — `build_sensitive_corpus(root)` writes a
  labelled, **secret-free** skeleton (published BIP39 test vector, BDB/KDBX magic
  stubs, dummy Ethereum-keystore + MetaMask vault JSON, a freshly generated throwaway
  OpenSSH key, WIF/EVM decoys, Monero throwaway phrase) plus benign decoys as negative
  controls. `RESERVED_RULE_FAMILIES` reserves every D2-09 tool family.
- **`tests/conftest.py`** — additive `cas_dest` (single-fs `staging/`+`INGEST/`+`archive/`),
  `mock_preflight_platform` (factory: D2-20 fatal set + EXDEV/degrade knobs), and
  `multi_drive_catalog` fixtures. M0 fixtures untouched.
- **`tests/integration/test_fixtures_smoke.py`** — five unmarked smoke tests proving
  cross-drive dedup, small-N scale correctness, sensitive labelling, tmp-only writes,
  and the benchmark opt-in guard.

## Verification

- `uv run pytest -q tests/integration/test_fixtures_smoke.py -x` → **5 passed**.
- `uv run pytest -q -m "not slow and not hardware and not benchmark"` → **128 passed,
  4 deselected** (123-test M0 baseline preserved; +5 new).
- `uv run ruff check tests/fixtures tests/conftest.py tests/integration/test_fixtures_smoke.py`
  → clean.
- `import tests.fixtures.{multi_drive,scale,sensitive_corpus}` all import cleanly.
- Benchmark-literal guard: `grep -v '^\s*#' tests/fixtures/*.py | grep -c "10_000_000"`
  → **0**.

## Deviations from Plan

### Auto-fixed / clarifications

**1. [Rule 3 - Ordering] Per-task verify gates depend on the Task 3 smoke file.**
- **Found during:** Tasks 1–2. Their `<automated>` verify commands name subtests
  (`test_multi_drive_has_cross_drive_dupes`, `test_scale_small_and_sensitive_labels`)
  that live in `tests/integration/test_fixtures_smoke.py`, which the plan assigns to
  Task 3 — a chicken-and-egg across atomic commits.
- **Fix:** Tasks 1 and 2 were verified at commit time via equivalent ad-hoc
  `uv run python` checks (import + the exact SQL/label assertions the smoke subtests
  make) plus `ruff`; the authoritative smoke gate ran in full at Task 3 and again as
  the final gate. All three commits are atomic and independently sound.

**2. [Clarification] 10M/4M literals kept out of `scale.py` entirely.**
- The plan's acceptance grep (`grep -v '^\s*#' … | grep -c "10_000_000"` is 0) does
  not strip docstrings, so putting the literal in the docstring would fail it. The
  scale docstring therefore refers to "10M rows / 4M objects" in words; the literal
  never appears in the file. The static smoke guard additionally strips the module
  docstring via `ast` and asserts both `10_000_000` and `4_000_000` are absent from
  executable code — a stronger guard than requested, satisfying both checks.

**3. [Clarification] Decoys excluded from the returned `SensitiveItem` list.**
- The acceptance requires every returned `SensitiveItem` to have
  `expected_force_keep is True`; benign decoys must not flag. Decoys are therefore
  written to disk as negative controls and exposed via the module constant
  `DECOY_RELPATHS`, not returned from `build_sensitive_corpus`.

**4. [Note] `seed_drive(source_root=...)` is part of the documented contract but
unused in the DB insert.** The scale generator passes `source_root=None` (no on-disk
tree). Kept the parameter to preserve the multi-drive call shape for later plans.

## Threat model adherence

- **T-02.3-01 (tmp-only writes):** every generator writes strictly under the passed
  tmp root; `test_fixtures_write_only_under_tmp` fails the build if any source tree or
  `cas_dest` path resolves outside `tmp_path`.
- **T-02.3-02 (scale DoS):** `generate_scale_catalog` is a plain factory, never autouse
  and never invoked at full scale at import; `test_scale_generator_not_invoked_on_default_run`
  statically enforces the benchmark opt-in.
- **T-02.3-03 (no secrets in repo):** sensitive corpus uses only the published BIP39
  test vector, magic-byte stubs, dummy JSON, and freshly generated throwaway keys; the
  module docstring states this plainly.
- **G1 / NFR-1 (no source-drive writes):** no code path opens any real/source path for
  writing; all writes are synthetic material under the pytest tmp sandbox.

## Known Stubs

The sensitive corpus is a deliberate M1 **skeleton** (per objective and A3): it seeds
labels and shapes for each D2-09 family, with `RESERVED_RULE_FAMILIES` reserving
Electrum/MultiBit families that have no artifact yet. 02-06 grows this into the fuller
recall corpus at M2 — documented and intended, not a blocking stub.

## Self-Check: PASSED

All five created files present; SUMMARY present; all three task commits
(b4fcb36, acdaa59, 4f16a4e) found in git history.
