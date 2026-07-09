# Codebase Structure

**Analysis Date:** 2026-07-09

## Directory Layout

```
diskarchiver/
├── src/diskarchiver/          # The package (src-layout, hatchling build)
│   ├── cli.py                 # click command group — one function per verb
│   ├── config.py              # Config dataclass, TOML loader, RulePack loader
│   ├── events.py               # Audit-trail dual-write (events table + JSONL)
│   ├── identity.py             # Volume identity capture/matching helpers
│   ├── snapshot.py             # Safe live-WAL catalog snapshot
│   ├── commands/               # One module per CLI verb ("run(config_path,...)")
│   ├── catalog/                # SQLite connection, migrations, schema, writer
│   ├── platform/                # OS boundary (macOS/Linux/Windows adapters)
│   ├── scan/                   # Walk + hash + signal-sniff + health monitor
│   ├── cas/                     # Content-addressed staging (store/tee/cleanup)
│   ├── disposition/             # Keep/skip rules, dir-decisions, bundles, sensitive
│   │   └── wordlists/           # BIP39 / Monero wordlists for sensitive detection
│   ├── classify/                # Tier-1 rules, Tier-2 orchestration, coverage, pilot
│   ├── llm/                     # Provider protocol + adapters (mock/openai/ollama)
│   │   └── adapters/
│   ├── vision/                   # Optional thumbnail + vision-routing slice
│   ├── feedback/                 # Mines corrections into exemplars/rule proposals
│   └── dedup/                     # Cross-drive duplicate reports
├── tests/
│   ├── unit/                    # Pure-function / single-module tests
│   ├── integration/              # Multi-module / CLI-command-level tests
│   ├── chaos/                    # kill-9 / crash-resume fault-injection tests
│   ├── fixtures/                 # Shared fixture builders (catalog_m1, multi_drive, scale, sensitive_corpus)
│   └── conftest.py               # pytest fixtures shared across all test dirs
├── config/                       # Shipped, versioned TOML rule packs (D2-22)
│   ├── junk.toml
│   ├── bundles.toml
│   ├── sensitive.toml
│   ├── categories.toml
│   └── taxonomy.md
├── research/                      # Desk-research answering open SPEC questions
├── .planning/                     # GSD workflow artifacts (phases, quick tasks, todos, codebase docs)
├── scratchpad/                    # Ad-hoc/temp working files (not part of the package)
├── SPEC.md                        # The full normative contract (PRD-equivalent)
├── README.md                      # Quick-start dev instructions
├── pyproject.toml                 # Package metadata, deps, ruff/pytest config
├── uv.lock                        # Locked dependency versions (uv package manager)
└── diskarchiver.toml               # Local, gitignored runtime config (destination, LLM endpoint, etc.)
```

## Directory Purposes

**`src/diskarchiver/commands/`:**
- Purpose: one `run()` implementation per CLI verb; the only layer `cli.py` imports from.
- Contains: `register.py`, `attach.py`, `scan.py`, `status.py`, `capture.py`, `ingest.py`, `preflight_dest.py`, `dupes.py`, `estimate.py`, `report.py`, `export.py`, `classify.py`, `pilot.py`, `approve.py`, `reject.py`, `snapshot.py`.
- Key files: `__init__.py` (`open_catalog`, `resolve_platform`, `slugify`, `slug_taken`, `unique_slug` — shared by every verb).

**`src/diskarchiver/catalog/`:**
- Purpose: everything about the SQLite catalog — connection factory, schema, forward-only migrations, the single writer thread.
- Contains: `db.py`, `migrations.py`, `writer.py`, and the raw DDL scripts `schema.sql` (M0 baseline, frozen), `schema_m1.sql` (M1 extension: objects/classifications/tree_instances/plans/plan_items/exclusions + views), `schema_dir_decisions.sql` (Gate-1 ledger), `schema_scan_exclude.sql` (single `ALTER TABLE` adding `files.excluded_reason`).
- Key files: `migrations.py` (`_MIGRATIONS` ordered list, `SCHEMA_VERSION`), `writer.py` (`CatalogWriter`).

**`src/diskarchiver/platform/`:**
- Purpose: the sole OS-specific boundary (DD-11); every mount/SMART/sleep/path-probe call funnels through here.
- Contains: `base.py` (ABC + shared dataclasses: `VolumeIdentity`, `SmartResult`, `ReadOnlyResult`, `DestinationCapabilities`, `TimeMachineSnapshot`), `macos.py` (primary, fully supported), `linux.py`, `windows.py` (structurally present, CI-tested where possible), `__init__.py` (`get_platform()` factory).

**`src/diskarchiver/scan/`:**
- Purpose: read-only drive traversal and the per-file work done in one read pass.
- Contains: `walk.py` (deterministic byte-lex walk, `WalkEntry`), `hasher.py` (BLAKE3, cutoff-driven single/multi-thread), `signals.py` (MIME/kind/EXIF/text-encoding sniffing, `ExifBatch`), `health.py` (`HealthMonitor`, SMART interpretation, retry-storm detection), `exclude.py` (`ExcludeMatcher`, path-exclusion patterns), `pipeline.py` (`scan_drive` — the plain scan-only pipeline), `capture.py` (`capture_drive` — the fused scan+tee pipeline).

**`src/diskarchiver/cas/`:**
- Purpose: content-addressed staging — verify-then-publish object storage on the destination.
- Contains: `store.py` (`stage_object`, `finalize_published_temp`, `cas_object_path`, `is_staged`, `IntegrityError`, `StageResult`), `tee.py` (single-read tee-while-hash for fused capture), `cleanup.py` (orphaned/partial `.tmp-*` sweep).

**`src/diskarchiver/disposition/`:**
- Purpose: turns scanned files into keep/skip verdicts and structural groupings (bundles, sensitive content, Time Machine backups, human-reviewed directory decisions).
- Contains: `rules.py` (`compose_object_dispositions`), `decisions.py` (Gate-1 `dir_decisions` ledger, `resolve_verdict`, `record_decision`), `junk.py`, `bundles.py` (`BundleConfig`), `sensitive.py`, `manifest.py`, `timemachine.py`, `treehash.py`.
- Key files: `wordlists/bip39_english.py`, `wordlists/monero_english.py` (seed-phrase-shaped sensitive detection wordlists, generated/vendored data — not hand-edited).

**`src/diskarchiver/classify/`:**
- Purpose: Tier-1 rule placement, Tier-2 LLM orchestration, coverage/pilot evaluation.
- Contains: `placement_rules.py` (`place_objects_tier1`), `tier2.py`, `coverage.py` (`tier1_coverage`, `taxonomy_fit_report`), `pilot.py`, `tree_verdict.py`, `provenance.py`, `excerpt.py` (CAS excerpt assembly for LLM prompts).

**`src/diskarchiver/llm/`:**
- Purpose: the sole Tier-2 access path — provider protocol, schema, validation, retry, prompt versioning.
- Contains: `protocol.py` (`Provider`, `Capabilities`), `__init__.py` (`get_provider`, `LLMConfigError`), `schema.py`, `validate.py`, `prompt.py`, `retry.py`, `batch.py`, `estimate.py`.
- Key files: `adapters/mock.py` (deterministic test provider), `adapters/openai_compat.py`, `adapters/ollama_native.py` (real local-runtime adapters).

**`src/diskarchiver/vision/`:**
- Purpose: optional, fully de-scopable slice (`[vision].enabled`) — thumbnails + coarse image routing.
- Contains: `thumbnails.py`, `classify.py`.

**`src/diskarchiver/feedback/`:**
- Purpose: mines human classification corrections into few-shot exemplars and candidate Tier-1 rule proposals (never auto-applied).
- Contains: `miner.py`.

**`src/diskarchiver/dedup/`:**
- Purpose: cross-drive duplicate factor / largest duplicate group reporting.
- Contains: `reports.py`.

**`config/`:**
- Purpose: shipped, versioned rule packs read by `config.load_rule_pack` at runtime (not Python code).
- Contains: `junk.toml`, `bundles.toml`, `sensitive.toml`, `categories.toml` (TOML rule packs with a top-level `version` key), `taxonomy.md` (human-readable taxonomy reference).
- Generated: No. Committed: Yes — these are load-bearing runtime data, not build artifacts.

**`tests/unit/`:**
- Purpose: pure-function and single-module tests with no filesystem/catalog integration beyond an in-memory SQLite connection.
- Naming: `test_<module_or_concern>.py`, mirroring the source module it covers where practical (`test_catalog.py`, `test_platform.py`, `test_events.py`).

**`tests/integration/`:**
- Purpose: multi-module or CLI-command-level tests exercising real catalog files, multi-drive scenarios, gate/threshold checks (`test_m1_gate.py`, `test_gate1_approval.py`, `test_tier1_coverage.py`), and throughput/scale benchmarks (marked `slow`/`benchmark`).

**`tests/chaos/`:**
- Purpose: `kill -9` / crash-mid-write fault-injection tests proving catalog-as-checkpoint resume actually survives a real process kill (not just a clean exception path).
- Contains: `test_kill9_cas_write.py`, `test_kill9_resume.py`, `test_kill9_snapshot.py`, `test_ingest_resume.py`.

**`tests/fixtures/`:**
- Purpose: shared, reusable fixture builders imported by unit/integration/chaos tests.
- Contains: `catalog_m1.py` (pre-migrated M1 catalog builder), `multi_drive.py`, `scale.py` (large synthetic corpora for benchmark tests), `sensitive_corpus.py`.

**`.planning/`:**
- Purpose: GSD workflow state — phase plans, quick-task logs, pending/completed todos, and this `codebase/` directory of mapping documents.
- Generated: partially (this directory's `.md` files are regenerated by `/gsd-map-codebase`). Committed: Yes.

**`research/`:**
- Purpose: desk-research documents resolving SPEC open questions (health thresholds, config seeds, LLM design, platform adapters, performance, data model, deferred-deployment decisions).
- Generated: No. Committed: Yes.

**`scratchpad/`:**
- Purpose: ad-hoc temporary working files, not part of the shipped package or its tests.
- Generated: Yes (ephemeral). Committed: check per-file — not covered by a blanket gitignore rule; treat as disposable.

## Key File Locations

**Entry Points:**
- `src/diskarchiver/cli.py`: the `diskarchiver` console-script entry point (`main`).

**Configuration:**
- `src/diskarchiver/config.py`: `Config` dataclass, TOML loader (`load`), rule pack loader (`load_rule_pack`).
- `diskarchiver.toml` (repo root, gitignored): the actual local runtime config — destination path, LLM endpoint, pipeline tuning. Baked-in defaults in `config.py` mean the tool runs with none present.
- `pyproject.toml`: package metadata, dependencies, `[tool.ruff]`, `[tool.pytest.ini_options]`.

**Core Logic:**
- `src/diskarchiver/catalog/writer.py`: the single-writer concurrency primitive everything else depends on.
- `src/diskarchiver/scan/pipeline.py` / `scan/capture.py`: the two per-drive processing pipelines (scan-only vs. fused scan+tee).
- `src/diskarchiver/disposition/rules.py`: keep/skip verdict composition — the crux of G1 completeness-with-proof.
- `src/diskarchiver/catalog/schema.sql` + `schema_m1.sql`: the normative data model (mirrors SPEC.md §10).

**Testing:**
- `tests/conftest.py`: shared pytest fixtures/markers setup across `unit/`, `integration/`, `chaos/`.
- `tests/unit/test_no_source_write.py`: static audit that no code path writes to a source path.

## Naming Conventions

**Files:**
- One noun-ish module per concern, lowercase with underscores: `placement_rules.py`, `tree_verdict.py`, `preflight_dest.py`.
- Command modules are named exactly after their CLI verb (`scan.py` ↔ `diskarchiver scan`, `preflight_dest.py` ↔ `diskarchiver preflight-dest` with the hyphen replaced by an underscore for the importable module name).
- Schema DDL files are named `schema.sql` (frozen M0 baseline) then `schema_<extension-name>.sql` per subsequent migration (`schema_m1.sql`, `schema_dir_decisions.sql`, `schema_scan_exclude.sql`) — the filename documents which migration introduced it.
- Test files mirror `test_<thing-under-test>.py`, with `test_kill9_*` reserved for chaos/fault-injection scenarios.

**Directories:**
- One directory per bounded subsystem, all lowercase, no underscores in the directory name itself (`cas`, `scan`, `disposition`, `classify`, `llm`, `vision`, `feedback`, `dedup`).
- Every subsystem directory has an `__init__.py` that documents (in its module docstring) the subsystem's contract/invariants — read the `__init__.py` first when orienting in an unfamiliar directory.

## Where to Add New Code

**New CLI verb:**
- Add a `@main.command()` function in `src/diskarchiver/cli.py` that lazy-imports and delegates to a new module.
- Implementation: `src/diskarchiver/commands/<verb>.py`, exposing `run(config_path, ...) -> list[str]` and raising `click.ClickException` on user error; use `open_catalog`/`resolve_platform` from `commands/__init__.py`.
- Tests: a `tests/unit/test_<verb>_command.py` (mock/in-memory catalog) and, if it touches a real pipeline, a `tests/integration/test_<verb>.py`.

**New schema table/column:**
- Add a new `schema_<name>.sql` file under `src/diskarchiver/catalog/` using `CREATE TABLE/INDEX/VIEW IF NOT EXISTS` (extend-only, R-OQ2) — never edit `schema.sql` or an already-shipped migration script.
- Register it as the next `(target_version, callable)` tuple in `_MIGRATIONS` in `src/diskarchiver/catalog/migrations.py`; bump nothing else — `SCHEMA_VERSION` derives automatically from the list.
- Tests: `tests/unit/test_migration_<NNN>_<name>.py` following the pattern of `test_migration_002_m1.py`.

**New rule pack:**
- Add `config/<name>.toml` with a top-level `version` key; load it via `config.load_rule_pack("<name>")` from the consuming command/module — never parse it ad hoc.

**New Platform capability:**
- Add the method to the ABC in `src/diskarchiver/platform/base.py` first (with a fail-safe/conservative default documented), then implement it in `macos.py` (primary target) and stub/best-effort it in `linux.py`/`windows.py`.

**New LLM provider adapter:**
- Add `src/diskarchiver/llm/adapters/<name>.py` implementing the `Provider` protocol (`probe`/`classify_batch`/`estimate_run`).
- Wire it into `get_provider` in `src/diskarchiver/llm/__init__.py` as a new `if name == "<name>":` branch with a lazy import — the local-only host guard (`_assert_local`) runs before that import and needs no changes.

**Utilities:**
- Cross-cutting helpers with no clear subsystem home (audit logging, slug generation) live at package top-level (`src/diskarchiver/events.py`) or in `commands/__init__.py` if they are command-orchestration helpers specifically.

## Special Directories

**`config/`:**
- Purpose: runtime rule-pack data consumed by `config.load_rule_pack`.
- Generated: No. Committed: Yes.

**`.planning/`:**
- Purpose: GSD workflow artifacts (phase plans, quick-task records, todos, this codebase map).
- Generated: Yes, by GSD commands (`/gsd-map-codebase`, `/gsd-plan-phase`, etc.). Committed: Yes.

**`research/`:**
- Purpose: desk-research backing SPEC.md's open decisions.
- Generated: No (human/AI-authored analysis). Committed: Yes.

**`.venv/`, `.pytest_cache/`, `.ruff_cache/`, `**/__pycache__/`:**
- Purpose: local tool caches / virtualenv.
- Generated: Yes. Committed: No (gitignored).

**`*.sqlite`, `*.sqlite-wal`, `*.sqlite-shm`, `*.events.jsonl` (repo root, e.g. `catalog.sqlite`, `catalog_adata.sqlite`):**
- Purpose: real/example runtime catalogs and their audit sinks produced by actually running the tool against real drives.
- Generated: Yes. Committed: No (gitignored — "never commit real catalogs").

**`scratchpad/`:**
- Purpose: disposable working files.
- Generated: Yes. Committed: not blanket-ignored — treat as transient regardless.

---

*Structure analysis: 2026-07-09*
