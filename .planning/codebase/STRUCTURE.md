# Codebase Structure

**Analysis Date:** 2026-07-10

## Directory Layout

```
diskarchiver/
├── src/diskarchiver/         # The only importable package (src-layout, hatchling)
│   ├── cli.py                 # click group; one @main.command() per verb
│   ├── config.py              # TOML config loader + versioned rule-pack loader
│   ├── events.py              # Audit-trail dual-write (events table + JSONL)
│   ├── identity.py            # Volume identity matching / contradiction detection
│   ├── snapshot.py            # Crash-safe catalog snapshot (FR-I6)
│   ├── commands/               # One module per CLI verb (thin orchestration)
│   ├── catalog/                # Connection factory, migrations, writer, schema*.sql
│   ├── scan/                   # Read-only walk + hash + signal-sniff pipeline
│   ├── cas/                    # Content-addressed staging (destination-side store)
│   ├── selection/               # Tier-1 keep/skip engine, detectors, Gate-1 ledger
│   │   └── wordlists/           # Embedded BIP-39 / Monero mnemonic wordlists
│   ├── classify/                # Tier-1 placement + Tier-2/pilot orchestration
│   ├── llm/                     # NFR-11 local-only LLM Provider layer
│   │   └── adapters/             # mock / openai_compat / ollama_native providers
│   ├── dedup/                   # Cross-drive dedup + novelty report queries
│   ├── feedback/                # FR-C7 manual-correction → exemplar/rule miner
│   ├── vision/                   # Optional, de-scopable vision slice (D3-08)
│   └── platform/                 # DD-11 OS boundary: base ABC + macos/linux/windows
├── tests/
│   ├── unit/                    # Fast, isolated; one test module per source module
│   ├── integration/              # Multi-component flows through the CLI/catalog
│   ├── chaos/                    # kill-9 / crash-recovery fault-injection tests
│   ├── fixtures/                 # Shared pytest fixtures (catalog, multi-drive, scale)
│   └── conftest.py
├── config/                       # Shipped rule packs consumed by config.load_rule_pack
│   ├── junk.toml                 # FR-S6 junk-pattern rules
│   ├── bundles.toml              # FR-S7 macOS bundle detection rules
│   ├── sensitive.toml            # FR-S11 sensitive-material detector config
│   ├── categories.toml           # Tier-1 kind→taxonomy category map
│   └── taxonomy.md                # Human-readable nine-bucket taxonomy reference
├── research/                     # Desk-research answering SPEC open questions
├── .planning/                    # GSD workflow artifacts (roadmap, phases, quick tasks)
├── SPEC.md                       # The full normative contract (source of truth)
├── CLAUDE.md                     # Project instructions for AI agents
├── diskarchiver.toml              # Example/live runtime config (destination, health, etc.)
├── pyproject.toml                 # uv/hatchling packaging, pytest + ruff config
└── uv.lock                        # Locked dependency versions
```

## Directory Purposes

**`src/diskarchiver/commands/`:**
- Purpose: one `run()` function per CLI verb; the only layer that opens a
  catalog connection, wraps a `CatalogWriter` lifecycle, and calls
  `events.emit`
- Contains: `register.py`, `attach.py`, `scan.py`, `status.py`, `capture.py`,
  `ingest.py`, `preflight_dest.py`, `dupes.py`, `estimate.py`, `report.py`,
  `export.py`, `classify.py`, `pilot.py`, `approve.py`, `reject.py`,
  `snapshot.py`
- Key files: `src/diskarchiver/commands/__init__.py` (shared helpers:
  `open_catalog`, `resolve_platform`, `slugify`, `unique_slug`)

**`src/diskarchiver/catalog/`:**
- Purpose: the single source of truth (DD-1) — SQLite schema, migrations,
  connection management, single-writer serialization
- Contains: `db.py`, `migrations.py`, `writer.py`, `schema.sql` (frozen M0
  baseline), `schema_m1.sql`, `schema_dir_decisions.sql`,
  `schema_scan_exclude.sql` (additive extension files, never edited once
  shipped — see Naming Conventions)
- Key files: `src/diskarchiver/catalog/migrations.py` (the ordered,
  forward-only `_MIGRATIONS` list and `SCHEMA_VERSION`)

**`src/diskarchiver/scan/`:**
- Purpose: read-only drive walking, BLAKE3 hashing, inline MIME/EXIF signal
  capture, drive-health monitoring, path exclusion
- Contains: `walk.py`, `hasher.py`, `signals.py`, `health.py`, `exclude.py`,
  `pipeline.py` (the `scan`-verb pipeline), `capture.py` (the fused
  `capture`-verb pipeline)
- Key files: `src/diskarchiver/scan/pipeline.py` (`scan_drive`),
  `src/diskarchiver/scan/capture.py` (`capture_drive`)

**`src/diskarchiver/cas/`:**
- Purpose: content-addressed staging on the destination side; the only place
  that publishes bytes into `staging/objects/<hex[:2]>/<hex>`
- Contains: `store.py` (verify-and-publish core, two entrypoints), `tee.py`
  (bounded destination-write worker pool), `cleanup.py` (teed-then-skipped
  auto-clean + gated cleanup)
- Key files: `src/diskarchiver/cas/store.py`

**`src/diskarchiver/selection/`:**
- Purpose: Tier-1 keep/skip decision engine (FR-C9), directory-level Gate-1
  ledger, and the detectors that feed it (bundles, containers, sensitive
  material, Time Machine)
- Contains: `rules.py` (closed skip vocabulary + keep-dominance composition),
  `decisions.py` (Gate-1 approve/reject cascade), `junk.py`, `sensitive.py`,
  `bundles.py`, `containers.py`, `timemachine.py`, `treehash.py`,
  `manifest.py` (skip-manifest renderer), `wordlists/` (embedded BIP-39/Monero
  mnemonic lists for the sensitive detector)
- Key files: `src/diskarchiver/selection/rules.py`
- Naming note: this package was renamed from `disposition/` on 2026-07-09
  (CLI flag `--disposition` → `--select`, config key
  `selection_skip_min_confidence`). Three sanctioned literal `"disposition"`
  byte-strings remain deliberately for idempotency/on-wire compatibility: the
  stored `classifications.stage` token, the FR-C4 on-wire field, and a Tier-1
  prompt vocabulary line. Do not rename these three; do not introduce new
  ones.

**`src/diskarchiver/classify/`:**
- Purpose: Tier-1 deterministic placement engine, Tier-2 LLM orchestration,
  coverage/taxonomy-fit reporting, and the label-free M2 gate scorer
- Contains: `placement_rules.py` (Tier-1, closed `NINE_BUCKETS` vocabulary),
  `tier2.py` (Tier-2 orchestration), `tree_verdict.py` (ambiguous-tree
  selection), `excerpt.py` (bounded CAS placement excerpt), `provenance.py`
  (path-provenance aggregation), `coverage.py` (FR-C2/D3-12 reporting),
  `pilot.py` (label-free M2 gate scorer — rewritten 2026-07-10 as a
  label-free gate; no hand-labelled gold set)
- Key files: `src/diskarchiver/classify/placement_rules.py`,
  `src/diskarchiver/classify/tier2.py`, `src/diskarchiver/classify/pilot.py`

**`src/diskarchiver/llm/`:**
- Purpose: the ONLY Tier-2 access path (NFR-11); local-only Provider
  abstraction, schema, prompt rendering, retry ladder
- Contains: `protocol.py` (Provider contract + `Capabilities`), `schema.py`
  (single FR-C4 schema source), `validate.py`, `prompt.py`, `retry.py`,
  `batch.py` (input selection + token-budget packing), `estimate.py` (FR-C8
  run estimator), `adapters/` (`mock.py`, `openai_compat.py`,
  `ollama_native.py`)
- Key files: `src/diskarchiver/llm/__init__.py` (`get_provider` factory +
  local-only host guard)

**`src/diskarchiver/platform/`:**
- Purpose: the ONLY OS-specific boundary (DD-11)
- Contains: `base.py` (`Platform` ABC + value types + `get_platform()`
  factory), `macos.py` (complete implementation), `linux.py`/`windows.py`
  (structurally present, skeletal — full parity is a later milestone)
- Key files: `src/diskarchiver/platform/base.py`

**`src/diskarchiver/dedup/`, `feedback/`, `vision/`:**
- Purpose: smaller, focused feature packages — cross-drive dedup/novelty
  reporting (`dedup/reports.py`), FR-C7 correction mining
  (`feedback/miner.py`), and the optional/de-scopable vision slice
  (`vision/thumbnails.py`, `vision/classify.py`)
- Contains: one primary module each plus an `__init__.py` docstring describing
  scope

**`config/`:**
- Purpose: shipped, versioned rule packs consumed by
  `config.load_rule_pack(name)`; separate from `diskarchiver.toml` (runtime
  config) — these are correctness-critical rule content, not settings
- Contains: `junk.toml`, `bundles.toml`, `sensitive.toml`, `categories.toml`,
  `taxonomy.md`
- Key files: `src/diskarchiver/config.py::_DEFAULT_RULE_PACK_DIR` anchors this
  directory at the repo root (two parents up from `config.py`) regardless of
  process cwd

**`tests/`:**
- Purpose: pytest suite, split by test weight/purpose
- Contains: `unit/` (one test module per source module, isolated), `integration/`
  (multi-component flows exercised through the CLI/catalog), `chaos/`
  (kill-9 / crash-recovery fault injection), `fixtures/` (shared pytest
  fixtures: `catalog_m1.py`, `multi_drive.py`, `scale.py`,
  `sensitive_corpus.py`)
- Key files: `tests/conftest.py`

**`.planning/`:**
- Purpose: GSD workflow artifacts — roadmap, phase plans, quick-task logs,
  requirements, this codebase map
- Contains: `PROJECT.md`, `ROADMAP.md`, `REQUIREMENTS.md`, `STATE.md`,
  `config.json`, `phases/`, `quick/`, `todos/`, `codebase/` (this directory)
- Generated: partially (command output); Committed: yes

**`research/`:**
- Purpose: desk research resolving SPEC open questions (`Q-*`/`OQ-*` labels
  referenced throughout source docstrings)
- Contains: `RESEARCH.md` (index), `A-tracked-or-items.md`, `B1`–`B7` topic
  files, `tier2-llm-io-examples.md`

## Key File Locations

**Entry Points:**
- `src/diskarchiver/cli.py`: click group + all 16 verb definitions
- `pyproject.toml` `[project.scripts]`: `diskarchiver = "diskarchiver.cli:main"`

**Configuration:**
- `src/diskarchiver/config.py`: `Config` dataclass, `load()`, `load_rule_pack()`
- `diskarchiver.toml` (repo root, gitignored-or-example): runtime destination,
  health profiles, pipeline tuning, `[llm]`/`[classify]`/`[vision]`/`[scan]`
  tables
- `config/*.toml`: versioned rule-pack content (junk/bundles/sensitive/categories)

**Core Logic:**
- `src/diskarchiver/catalog/writer.py`: the single writer thread every mutation
  funnels through
- `src/diskarchiver/scan/capture.py` + `src/diskarchiver/cas/store.py`: the
  fused single-read hash+tee+publish path
- `src/diskarchiver/selection/rules.py`: closed skip vocabulary + keep-dominance
- `src/diskarchiver/classify/placement_rules.py`: closed 9-bucket taxonomy
  placement

**Testing:**
- `tests/unit/`: fast isolated tests, one module per source file (e.g.
  `test_placement_rules.py`, `test_cas_store.py`)
- `tests/integration/`: CLI-level and multi-component flows (e.g.
  `test_capture_command.py`, `test_m1_gate.py`, `test_pilot_bars.py`)
- `tests/chaos/`: crash/kill-9 fault-injection tests
- `tests/conftest.py`, `tests/fixtures/`: shared fixtures

## Naming Conventions

**Files:**
- `snake_case.py` throughout; one feature package per noun-phrase domain
  concept (`scan`, `selection`, `classify`, `cas`, `dedup`, `feedback`,
  `vision`, `platform`, `llm`)
- Command modules are named exactly after their CLI verb
  (`commands/capture.py` ↔ `diskarchiver capture`), except multi-purpose verbs
  that live in one module (`classify.py` handles `--select`/`--tier1`/
  `--tier2`/`--vision`/`--coverage`)
- Schema files: `schema.sql` is the frozen M0 baseline; each subsequent
  additive migration gets its own `schema_<name>.sql` file (`schema_m1.sql`,
  `schema_dir_decisions.sql`, `schema_scan_exclude.sql`) rather than editing
  the previous file — matches the forward-only, extend-only migration
  discipline in `catalog/migrations.py`
- Test files: `tests/unit/test_<module_or_feature>.py`,
  `tests/integration/test_<flow>.py`, `tests/chaos/test_<crash_scenario>.py`

**Directories:**
- Feature packages are flat, singular-domain-noun directories under
  `src/diskarchiver/` (no nested `core/`/`lib/`/`utils/` catch-alls); each has
  an `__init__.py` with a one-paragraph scope docstring
- `adapters/` and `wordlists/` are the only two second-level package
  directories (`llm/adapters/`, `selection/wordlists/`), used when a package
  has multiple interchangeable concrete implementations or large embedded data

## Where to Add New Code

**New CLI verb:**
- Add a `@main.command()` function in `src/diskarchiver/cli.py` that lazily
  imports and delegates to a new `src/diskarchiver/commands/<verb>.py` module
  exposing `run(config_path, ...) -> list[str]`
- Tests: a `tests/unit/test_<verb>_command.py` (or extend
  `tests/integration/` for a multi-step flow)

**New selection/placement rule:**
- Selection (keep/skip) logic: extend `src/diskarchiver/selection/rules.py`
  (respect the closed `SKIP_REASONS` vocabulary — add new reasons there, never
  inline)
- Placement (taxonomy) logic: extend `src/diskarchiver/classify/placement_rules.py`
  (respect the closed `NINE_BUCKETS` vocabulary)
- Rule pack content changes: edit the relevant `config/*.toml` file, bump its
  `version` key

**New LLM provider adapter:**
- Implementation: `src/diskarchiver/llm/adapters/<name>.py`, implementing the
  `Provider` protocol from `src/diskarchiver/llm/protocol.py`
- Wire it into `src/diskarchiver/llm/__init__.py::get_provider` (lazy import,
  behind the local-only host guard)
- Tests: `tests/unit/test_llm_protocol.py` pattern, or a dedicated
  `tests/unit/test_<adapter>.py`

**New catalog schema addition:**
- Never edit `schema.sql` (frozen M0 baseline) or any already-shipped
  `schema_*.sql` file in place
- Add a new `schema_<name>.sql` file with `CREATE TABLE/INDEX IF NOT EXISTS`
  (extend-only) or a forward-only `ALTER TABLE` if adding a column, then append
  a new `(target_version, migrate_fn)` tuple to `_MIGRATIONS` in
  `src/diskarchiver/catalog/migrations.py`

**Utilities:**
- Shared command-layer helpers: `src/diskarchiver/commands/__init__.py`
  (`open_catalog`, `resolve_platform`, `slugify`, `unique_slug`)
- Cross-cutting audit logging: `src/diskarchiver/events.py::emit` — call this,
  never write to the `events` table directly

## Special Directories

**`.planning/`:**
- Purpose: GSD workflow state (roadmap, phase plans, quick-task history,
  requirements, this codebase map)
- Generated: partially (phase/quick-task subdirectories are created by GSD
  commands)
- Committed: yes

**`research/`:**
- Purpose: desk-research memos resolving SPEC open questions before
  implementation
- Generated: no (hand-written)
- Committed: yes

**`config/`:**
- Purpose: shipped rule-pack content, loaded at runtime by
  `config.load_rule_pack`
- Generated: no
- Committed: yes

**`.venv/`, `.pytest_cache/`, `.ruff_cache/`, `__pycache__/`:**
- Purpose: local tooling/build artifacts
- Generated: yes
- Committed: no (gitignored)

**Root-level `catalog.sqlite` / `catalog_adata.sqlite` (+ matching
`.events.jsonl`):**
- Purpose: live/example runtime catalogs produced by running the tool against
  real or example data (e.g. the ADATA example corpus)
- Generated: yes, at runtime
- Committed: not applicable (working data, not source) — check `.gitignore`
  before assuming either way for a given file

---

*Structure analysis: 2026-07-10*
