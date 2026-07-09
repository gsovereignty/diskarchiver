<!-- refreshed: 2026-07-09 -->
# Architecture

**Analysis Date:** 2026-07-09

## System Overview

```text
┌───────────────────────────────────────────────────────────────────────────┐
│                          CLI Layer (click group)                          │
│                         `src/diskarchiver/cli.py`                         │
│  register / attach / scan / status / capture / ingest / preflight-dest /  │
│  dupes / estimate / report / export / classify / pilot / approve / reject │
│  / snapshot — each verb lazy-imports its command module and echoes its    │
│  `list[str]` return.                                                      │
└───────────────────┬─────────────────────────────────────────────────────┘
                     │  ctx.obj["config_path"] (--config override, D-16)
                     ▼
┌───────────────────────────────────────────────────────────────────────────┐
│                    Command Layer (one module per verb)                    │
│                     `src/diskarchiver/commands/*.py`                      │
│  `run(config_path, ...) -> list[str]`; raises click.ClickException on     │
│  user error. Shared helpers (`open_catalog`, `resolve_platform`,          │
│  `slugify`) live in `commands/__init__.py`.                               │
└──────┬──────────────┬───────────────┬──────────────┬─────────────────────┘
       │              │               │              │
       ▼              ▼               ▼              ▼
┌────────────┐ ┌──────────────┐ ┌────────────┐ ┌─────────────────────────┐
│  scan/*    │ │  cas/*       │ │disposition/│ │  classify/* + llm/* +   │
│ (walk+hash │ │ (content-    │ │ + dedup/   │ │  vision/* + feedback/*  │
│  pipeline) │ │  addressed   │ │ (keep/skip │ │  (Tier-1 rules, Tier-2  │
│            │ │  staging)    │ │  verdicts) │ │  LLM, vision, mining)   │
│`scan/      │ │`cas/store.py`│ │`disposition│ │`classify/placement_    │
│ pipeline.py│ │`cas/tee.py`  │ │ /rules.py` │ │ rules.py`, `classify/   │
│`scan/      │ │`cas/         │ │`disposition│ │ tier2.py`, `llm/*`,     │
│ walk.py`   │ │ cleanup.py`  │ │ /decisions.│ │ `vision/classify.py`    │
│`scan/      │ │              │ │ py`        │ │                         │
│ hasher.py` │ │              │ │            │ │                         │
└──────┬─────┘ └──────┬───────┘ └─────┬──────┘ └──────────┬──────────────┘
       │              │               │                   │
       └──────────────┴───────┬───────┴───────────────────┘
                               ▼
┌───────────────────────────────────────────────────────────────────────────┐
│              Catalog Layer — single SQLite writer (Pattern 1)             │
│                       `src/diskarchiver/catalog/*.py`                     │
│  `db.connect`/`connect_readonly` (WAL) → `migrations.apply` (forward-only,│
│  user_version-keyed) → one `CatalogWriter` thread drains a bounded queue  │
│  of `(sql, rows)` batches and commits every 500 rows / 5 s.               │
└───────────────────┬─────────────────────────────────────────────────────┘
                     │
                     ▼
┌───────────────────────────────────────────────────────────────────────────┐
│         Destination filesystem: staging/ + INGEST/ + archive/             │
│  (one filesystem, DD-3) — `catalog.sqlite` + `<stem>.events.jsonl`        │
│  audit sink sit alongside the catalog; CAS objects sharded under         │
│  `staging/objects/<hex[:2]>/<hex>`.                                      │
└───────────────────────────────────────────────────────────────────────────┘

        Cross-cutting: `platform/*` (OS boundary, DD-11) is called from
        `scan/`, `cas/`, `disposition/` (Time Machine) — never imported by
        the catalog or CLI layers directly except via `resolve_platform()`.
```

## Component Responsibilities

| Component | Responsibility | File |
|-----------|----------------|------|
| CLI group | Parses argv, resolves `--config`, delegates to command `run()` | `src/diskarchiver/cli.py` |
| Config loader | Merges baked defaults + TOML overlay (`diskarchiver.toml`) + rule packs | `src/diskarchiver/config.py` |
| Command modules | One `run()` per verb: orchestrates catalog open, pipeline, audit, commit | `src/diskarchiver/commands/*.py` |
| Catalog connection factory | WAL PRAGMAs, autocommit toggling, read-only URI connections | `src/diskarchiver/catalog/db.py` |
| Migrations | Forward-only schema evolution keyed on `PRAGMA user_version` | `src/diskarchiver/catalog/migrations.py` |
| CatalogWriter | The ONE write connection; batches `(sql, rows)` into short WAL transactions | `src/diskarchiver/catalog/writer.py` |
| Events | Dual-write audit trail: `events` table row + JSONL line, same transaction | `src/diskarchiver/events.py` |
| Platform boundary | ABC hiding all OS-specific mount/SMART/sleep-inhibit/path-probe behavior | `src/diskarchiver/platform/base.py`, `macos.py`, `linux.py`, `windows.py` |
| Scan pipeline | Walk → hash (BLAKE3) → signal-sniff → submit row via writer | `src/diskarchiver/scan/pipeline.py`, `walk.py`, `hasher.py`, `signals.py`, `health.py` |
| Fused capture pipeline | Scan + single-read tee into CAS + disposition compose | `src/diskarchiver/scan/capture.py`, `commands/capture.py` |
| CAS store | Write-path-verified, atomic-rename content-addressed object store | `src/diskarchiver/cas/store.py`, `tee.py`, `cleanup.py` |
| Disposition | Keep/skip verdict composition, junk/bundle/sensitive rules, dir-decision cascade | `src/diskarchiver/disposition/rules.py`, `decisions.py`, `junk.py`, `bundles.py`, `sensitive.py`, `manifest.py`, `timemachine.py`, `treehash.py` |
| Classification | Tier-1 deterministic placement, Tier-2 LLM orchestration, coverage/pilot reporting | `src/diskarchiver/classify/placement_rules.py`, `tier2.py`, `pilot.py`, `coverage.py`, `tree_verdict.py`, `provenance.py`, `excerpt.py` |
| LLM provider layer | Protocol + adapters (mock/openai_compat/ollama) selected purely by config | `src/diskarchiver/llm/protocol.py`, `__init__.py` (`get_provider`), `adapters/*.py`, `batch.py`, `retry.py`, `schema.py`, `validate.py`, `prompt.py`, `estimate.py` |
| Vision slice | Optional thumbnail generation + coarse EXIF-less image routing | `src/diskarchiver/vision/classify.py`, `thumbnails.py` |
| Feedback mining | Mines human corrections into few-shot exemplars / candidate Tier-1 rules | `src/diskarchiver/feedback/miner.py` |
| Dedup reporting | Cross-drive duplicate factor, largest duplicate groups | `src/diskarchiver/dedup/reports.py` |
| Snapshot | Safe snapshot of the live-WAL catalog for external inspection | `src/diskarchiver/snapshot.py` |
| Identity | Volume identity capture/matching helpers used by register/attach | `src/diskarchiver/identity.py` |

## Pattern Overview

**Overall:** Layered CLI-over-SQLite pipeline architecture with a single-writer concurrency model and a hard platform-abstraction seam. Not a web app, not a service (except the future `watch` daemon) — a long-running batch/CLI tool where each verb is a discrete, resumable unit of work against a durable SQLite catalog.

**Key Characteristics:**
- **Single writer, many readers** (SPEC §11.1, "Pattern 1"): exactly one `CatalogWriter` thread ever opens a write connection; every mutating command creates its own writer instance scoped to that command's run, closes it before touching the connection again, and readers use separate `connect_readonly()` URI connections that never block on WAL writers.
- **Catalog-as-checkpoint resume** (D-13/D-14): there is no separate journal/checkpoint file — the last committed batch of rows IS the resume point. Every `scan_id`/generation is resumable by re-deriving `skip_paths` from already-written rows.
- **Fail-closed on config-shaped inputs, fail-safe/degrade on environment probes**: rule packs (`config.RulePackError`) and the LLM local-only guard (`llm.LLMConfigError`) raise hard on malformed/misconfigured input; platform capability probes (SMART, path-length floors, provider `Capabilities`) default to conservative-but-non-fatal values so an unprobed environment degrades gracefully instead of crashing.
- **One process-wide OS boundary** (`platform.Platform`, DD-11): no module outside `platform/` calls `diskutil`/`smartctl`/OS-specific `os.stat` quirks directly.
- **Extend-only schema evolution** (R-OQ2): migrations `CREATE TABLE/INDEX/VIEW IF NOT EXISTS` new M1+ structures onto the frozen M0 baseline rather than rewriting it; only migration 4 (`schema_scan_exclude.sql`) uses an `ALTER TABLE` to add a single column, and the base `schema.sql` stays frozen so a fresh DB never double-adds it.
- **Content-addressed, write-verified staging** (FR-I1/I4): nothing is ever "in the archive" until its bytes are re-hashed from the destination copy and atomically renamed into place; a crash leaves at most an orphaned `.tmp-*` sibling, never a partial-final object.
- **Audit-everything dual write** (FR-R2): every mutating operation emits one `events` row + one JSONL line in the same transaction as the row it explains, so the two can never diverge.

## Layers

**CLI (`src/diskarchiver/cli.py`):**
- Purpose: argument parsing, top-level `--config` resolution, thin `_echo()` of each command's returned lines.
- Contains: one `@main.command()` function per verb; each lazy-imports its `commands.<verb>` module inside the function body (keeps CLI import time cheap and avoids import cycles).
- Depends on: `diskarchiver.commands.*`, `diskarchiver.config` (only for the `preflight-dest` destination check).
- Used by: the `diskarchiver` console-script entry point (`pyproject.toml` `[project.scripts]`).

**Commands (`src/diskarchiver/commands/*.py`):**
- Purpose: orchestrate one verb end-to-end — open catalog, validate drive/slug state, run the relevant pipeline, emit audit events, commit, close.
- Location: `src/diskarchiver/commands/`.
- Contains: one module per verb (`register.py`, `attach.py`, `scan.py`, `status.py`, `capture.py`, `ingest.py`, `preflight_dest.py`, `dupes.py`, `estimate.py`, `report.py`, `export.py`, `classify.py`, `pilot.py`, `approve.py`, `reject.py`, `snapshot.py`), plus shared helpers in `__init__.py` (`open_catalog`, `resolve_platform`, `slugify`, `slug_taken`, `unique_slug`).
- Depends on: `catalog/`, `scan/`, `cas/`, `disposition/`, `classify/`, `llm/`, `vision/`, `feedback/`, `platform/`, `config.py`, `events.py`.
- Used by: `cli.py` only (never imported by lower layers — no upward dependency).

**Catalog (`src/diskarchiver/catalog/*.py`):**
- Purpose: own the SQLite connection lifecycle, schema, and the single write path.
- Contains: `db.py` (connect/connect_readonly + PRAGMAs), `migrations.py` (forward-only DDL application), `writer.py` (`CatalogWriter` — the sole write-batching thread), `schema.sql`/`schema_m1.sql`/`schema_dir_decisions.sql`/`schema_scan_exclude.sql` (DDL scripts applied by migration number).
- Depends on: stdlib `sqlite3` only.
- Used by: every command module; `events.py`; `scan/pipeline.py` and `scan/capture.py` (via the writer object passed in, never their own connection).

**Platform (`src/diskarchiver/platform/*.py`):**
- Purpose: the ONLY place OS-specific behavior lives (DD-11) — mount/unmount, read-only remount, SMART probing, sleep inhibition, destination capability probing, Time Machine snapshot enumeration.
- Contains: `base.py` (the `Platform` ABC + shared value types: `VolumeIdentity`, `SmartResult`, `ReadOnlyResult`, `DestinationCapabilities`, `TimeMachineSnapshot`), `macos.py`/`linux.py`/`windows.py` (concrete adapters), `__init__.py` (`get_platform()` factory + re-exports).
- Depends on: stdlib only (`shutil`, `os`, `subprocess` inside concrete adapters).
- Used by: `commands.resolve_platform()` (lazy, testable/monkeypatchable), `scan/walk.py`, `scan/capture.py`, `disposition/timemachine.py`.

**Scan (`src/diskarchiver/scan/*.py`):**
- Purpose: read-only drive traversal, per-file hashing, signal extraction (MIME/kind/EXIF), health monitoring, path-exclusion matching.
- Contains: `walk.py` (deterministic byte-lex directory walk), `hasher.py` (BLAKE3, single/multi-threaded cutoff), `signals.py` (MIME sniff, EXIF batch via `exiftool -stay_open`, text-encoding sniff), `health.py` (per-drive `HealthMonitor`, SMART interpretation), `exclude.py` (`ExcludeMatcher`), `pipeline.py` (`scan_drive` — walk+hash+submit), `capture.py` (fused scan+tee variant used by the `capture` verb).
- Depends on: `platform/` (walk uses platform for stat quirks), `catalog.writer.CatalogWriter` (rows are submitted, never written directly).
- Used by: `commands/scan.py`, `commands/capture.py`.

**CAS (`src/diskarchiver/cas/*.py`):**
- Purpose: content-addressed, write-verified, atomically-published object staging.
- Contains: `store.py` (`stage_object`, `finalize_published_temp`, `cas_object_path`, `is_staged`, `IntegrityError`), `tee.py` (single-read tee-while-hashing used by fused capture), `cleanup.py` (orphan/partial temp sweep).
- Depends on: `scan.hasher` (re-hash-on-verify), stdlib `os`/`uuid`.
- Used by: `commands/capture.py`, `commands/ingest.py`.

**Disposition (`src/diskarchiver/disposition/*.py`):**
- Purpose: turn raw scanned files into keep/skip verdicts and structural groupings (junk, bundles, sensitive content, Time Machine backups, directory-decision cascades).
- Contains: `rules.py` (`compose_object_dispositions` — keep-dominance composition), `decisions.py` (Gate-1 directory-decision ledger + `resolve_verdict` cascade), `junk.py`, `bundles.py` (`BundleConfig`), `sensitive.py` (wordlist-driven sensitive detection, uses `wordlists/bip39_english.py` and `wordlists/monero_english.py`), `timemachine.py` (APFS Time Machine snapshot detection), `manifest.py`, `treehash.py` (Merkle tree hashing for bundle/tree identity).
- Depends on: `catalog` (reads/writes classifications, dir_decisions, tree_instances), `events.py`, `config.load_rule_pack`.
- Used by: `commands/capture.py`, `commands/classify.py`, `commands/approve.py`, `commands/reject.py`.

**Classify (`src/diskarchiver/classify/*.py`):**
- Purpose: Tier-1 deterministic placement, Tier-2 LLM orchestration (ambiguous-tree disposition + placement), coverage/taxonomy-fit reporting, pilot evaluation, feedback provenance.
- Contains: `placement_rules.py` (`place_objects_tier1`), `tier2.py` (LLM batch orchestration), `coverage.py` (`tier1_coverage`, `taxonomy_fit_report`), `pilot.py` (1k-object gate evaluation), `tree_verdict.py` (ambiguous-tree disposition propagation), `provenance.py`, `excerpt.py` (CAS excerpt assembly for LLM prompts).
- Depends on: `catalog`, `llm` (Provider protocol), `disposition.rules`, `config.load_rule_pack` (categories/taxonomy).
- Used by: `commands/classify.py`, `commands/pilot.py`.

**LLM (`src/diskarchiver/llm/*.py`):**
- Purpose: the sole Tier-2 access path (NFR-11) — provider selection, schema/validation, retry ladder, prompt versioning, throughput estimation.
- Contains: `protocol.py` (`Provider` Protocol, `Capabilities`), `__init__.py` (`get_provider` factory with local-only host guard), `schema.py`, `validate.py`, `prompt.py`, `retry.py` (parse→repair→single→review ladder), `batch.py`, `estimate.py`, `adapters/mock.py`, `adapters/openai_compat.py`, `adapters/ollama_native.py`.
- Depends on: nothing in the archive core — pure and side-effect-free with respect to source drives/CAS; item data is assembled upstream and passed in.
- Used by: `classify/tier2.py`, `commands/classify.py`, `commands/estimate.py`, `commands/pilot.py`.

**Vision (`src/diskarchiver/vision/*.py`):**
- Purpose: optional, de-scopable slice — CAS-sourced thumbnails + coarse routing of EXIF-less images via a local vision-capable model.
- Contains: `thumbnails.py`, `classify.py`.
- Depends on: `cas` (reads staged objects), `llm` (vision-capable provider).
- Used by: `commands/classify.py` (only when `--vision` and `[vision].enabled`).

**Feedback (`src/diskarchiver/feedback/*.py`):**
- Purpose: mine human corrections (rejected/modified classifications) into few-shot exemplars and candidate Tier-1 rule proposals.
- Contains: `miner.py`.
- Depends on: `catalog` (classifications history).
- Used by: `commands/classify.py --feedback`, `commands/pilot.py --feedback`.

**Dedup (`src/diskarchiver/dedup/*.py`):**
- Purpose: cross-drive duplicate reporting off the `v_dupes`/`v_object_locations` views.
- Contains: `reports.py`.
- Used by: `commands/dupes.py`.

## Data Flow

### Primary Ingest Path (`capture` verb, fused scan+tee)

1. CLI resolves `--config`, dispatches to `commands/capture.py:run` (`src/diskarchiver/commands/capture.py:76`).
2. Resolves the drive's persisted `mount_point` binding, gates on SMART prefail (`src/diskarchiver/commands/capture.py:79-100`).
3. Decides FUSED vs INDEX-ONLY mode from destination reachability + persisted `preflight-dest` verdict (`_resolve_mode`, `src/diskarchiver/commands/capture.py:54-73`).
4. Loads junk/sensitive/bundle rule packs fail-closed (`config.load_rule_pack`).
5. Runs `scan.capture.capture_drive`: one walk, one read per file — hashes, sniffs signals, and (if fused) tees bytes to a CAS temp in the same read (`src/diskarchiver/scan/capture.py`).
6. Each finished file row is submitted to the single `CatalogWriter` (never a second write connection).
7. Fused mode publishes each CAS temp via `cas.store.finalize_published_temp` — re-hash-from-destination, then atomic rename (`src/diskarchiver/cas/store.py:75-100`).
8. After the walk: Time Machine detection wiring, then `disposition.rules.compose_object_dispositions` backfills `objects` + writes `proposed` keep/skip `classifications` rows (keep-dominance).
9. Drive `status` advances `registered → scanned → classified`, each transition audited via `events.emit` (dual-write: `events` row + JSONL line) in the same commit.

### Classification Path (`classify` verb)

1. `--tier1`: `classify/placement_rules.place_objects_tier1` runs catalog-wide (per unique object) over keep-dispositioned objects, writing `placement`-stage `rule`-tier `classifications` rows.
2. `--tier2`: `classify/tier2.py` assembles per-object item data (metadata + `classify/excerpt.py` CAS excerpt + optional `feedback`-mined exemplars), calls `llm.get_provider(config)` → `Provider.classify_batch`, validates/repairs output via `llm/retry.py`'s parse→repair→single→review ladder, and writes `llm`-tier `classifications` rows keyed by `input_digest` (resumable, idempotent).
3. `--vision`: `vision/thumbnails.py` generates CAS-sourced thumbnails; `vision/classify.py` routes EXIF-less images through a vision-capable `Provider`.
4. `--coverage`: read-only — `classify/coverage.py` queries `tier1_coverage` (≥80% bar) and `taxonomy_fit_report`.
5. `--disposition`: backfills disposition verdicts for a drive already scanned (no source re-read) — same `disposition.rules.compose_object_dispositions` call `capture` makes inline.

### Gate-1 Human Review Path (`approve` / `reject`)

1. Operator inspects ambiguous directories (via `export`/`report`).
2. `approve <selector>` / `reject <selector>` (`src/diskarchiver/commands/approve.py`, `reject.py`) call `disposition.decisions.record_decision`, which inserts into `dir_decisions` and cascades most-specific-path-wins (`resolve_verdict`, `src/diskarchiver/disposition/decisions.py:56-73`).
3. Approved skips materialize into `classifications` as `approved` disposition rows — the exact surface the `v_unaccounted` view cites when checking retirement readiness (FR-V3).
4. Two absolute overrides never accept an approved skip regardless of directory verdict: `objects.sensitive=1` and `tree_instances.kind='backup:time-machine'` members.

**State Management:**
- All durable state lives in the SQLite catalog (`catalog.sqlite` by default, configurable via `catalog_path`); there is no in-memory application state that survives a process exit except the transient `CatalogWriter` queue (drained/flushed on every command exit).
- Drive lifecycle is a single `drives.status` state machine: `registered → scanned → classified → ingested → verified`, each transition event-audited.
- Object/classification state is content-addressed (`objects.hash` PRIMARY KEY) and stage/tier scoped (`classifications` composite key `(hash, stage, tier, source)`) so cross-tier resolution (rule vs. llm vs. manual) is a lookup, not a rewrite.

## Key Abstractions

**Platform (ABC):**
- Purpose: represents every OS-specific capability the tool ever needs (mount identity, read-only remount, SMART, sleep inhibition, destination probing, Time Machine).
- Examples: `src/diskarchiver/platform/base.py` (interface + shared dataclasses), `macos.py`, `linux.py`, `windows.py` (concrete adapters).
- Pattern: abstract base class + factory (`get_platform()`); every fact defaults conservative/fail-safe on probe failure (never silently reports "healthy").

**Provider (typing.Protocol):**
- Purpose: represents any local-only LLM runtime for Tier-2 classification.
- Examples: `src/diskarchiver/llm/protocol.py` (protocol + `Capabilities`), `adapters/mock.py`, `adapters/openai_compat.py`, `adapters/ollama_native.py`.
- Pattern: structural typing (`@runtime_checkable`) + config-driven factory (`get_provider`) — no `if model == ...` branching in call sites; a local-loopback guard is enforced in the factory before any adapter import.

**CatalogWriter (single-writer thread):**
- Purpose: represents the one and only SQLite write connection at any moment, regardless of how many concurrent drive pipelines are producing rows.
- Examples: `src/diskarchiver/catalog/writer.py`.
- Pattern: producer/consumer over a bounded `queue.Queue`; batches flush at 500 rows or 5 s, whichever first; a dead writer thread is observed promptly by producers via a captured exception + `threading.Event` (never a silent hang).

**Command `run()` shape:**
- Purpose: every verb implementation follows the identical shape so new verbs are predictable to add and review.
- Examples: any file in `src/diskarchiver/commands/`.
- Pattern: `open_catalog(config_path) → validate/resolve state → do the work (through a writer if mutating) → events.emit + conn.commit → return list[str]`; wrapped in `try/finally: conn.close()`.

**RulePack (frozen dataclass):**
- Purpose: represents one versioned, content-hashed TOML rule pack (junk/bundles/sensitive/categories/taxonomy) with an optional user overlay.
- Examples: `src/diskarchiver/config.py` (`RulePack`, `load_rule_pack`), `config/*.toml`.
- Pattern: fail-closed loader (`RulePackError`) — never returns an empty `sections` dict on a missing/malformed pack; overlay merge reuses the same `_overlay()` deep-merge as the main config.

## Entry Points

**`diskarchiver` console script:**
- Location: `src/diskarchiver/cli.py:main` (registered via `pyproject.toml` `[project.scripts] diskarchiver = "diskarchiver.cli:main"`).
- Triggers: shell invocation `diskarchiver <verb> [args]` (or `uv run diskarchiver ...`, `python -m diskarchiver.cli`).
- Responsibilities: parse global `--config`, dispatch to exactly one command's `run()`, echo returned lines, translate `click.ClickException` into a clean non-zero exit (never a raw traceback for a user error).

**Command `run()` functions:**
- Location: `src/diskarchiver/commands/*.py`.
- Triggers: called once per CLI invocation by the matching `cli.py` function.
- Responsibilities: the actual unit of work for one verb — see Data Flow above.

## Architectural Constraints

- **Threading:** exactly one background thread per command invocation that mutates the catalog — the `CatalogWriter` thread (`catalog/writer.py`). The main/CLI thread never opens a second write connection while a writer is live; readers use `connect_readonly()` on independent connections. `scan/pipeline.py`/`scan/capture.py` are otherwise single-threaded per drive; multi-drive concurrency (if driven by an external orchestrator) is safe only because every producer funnels through the same single writer.
- **Global state:** none at module scope beyond constants/dataclass defaults (`_DEFAULT_HEALTH_PROFILES`, `_DEFAULT_PIPELINE` in `config.py`) — these are deep-copied per `Config()` instantiation, never mutated in place. No process-wide singleton connection or cache exists; every command opens its own connection via `open_catalog`.
- **Circular imports:** avoided structurally — `commands/*.py` lazy-imports its own implementation inside each `cli.py` function body, and `llm/__init__.py`'s `get_provider` lazy-imports concrete adapters only when selected. This keeps `cli.py` import-cheap and keeps `llm`/`vision` optional-dependency-free until actually used.
- **No source-drive writes anywhere** (NFR-1/DD-5, enforced by `tests/unit/test_no_source_write.py` as a static audit): every write helper (`events._append_jsonl`, `platform.base._write_probe`, CAS copy/publish) uses a method-style `Path.open(...)`/explicit destination path, never a source path.
- **Single-writer discipline is manually preserved, not enforced by the type system:** command authors must remember to `writer.close()` before the surrounding `try/finally` touches `conn` directly again (see the nested `try/finally` in `commands/scan.py:154-173`); this is a convention documented in module docstrings, not a runtime guard.

## Anti-Patterns

### Bypassing `open_catalog`/`resolve_platform` shared helpers

**What happens:** a hypothetical new command module could call `catalog.db.connect()` and instantiate a `Platform` adapter directly instead of using `commands.open_catalog` / `commands.resolve_platform`.
**Why it's wrong:** `open_catalog` also runs `migrations.apply(conn)` and ensures the catalog's parent directory exists; skipping it risks opening a stale-schema connection. `resolve_platform` resolves the adapter lazily at call time specifically so tests can monkeypatch `diskarchiver.platform.get_platform`; a direct import defeats that seam.
**Do this instead:** always route through `commands/__init__.py`'s `open_catalog(config_path)` and `resolve_platform()`, as every existing command does (`src/diskarchiver/commands/scan.py:48`, `:73`).

### Opening a second write connection

**What happens:** creating a second `sqlite3.connect(path)` in read/write mode while a `CatalogWriter` is live.
**Why it's wrong:** SQLite permits exactly one writer globally even in WAL mode; a second write connection reintroduces contention/`SQLITE_BUSY` races the single-writer design exists to eliminate (SPEC §11.1 "Pattern 1").
**Do this instead:** every producer submits `(sql, rows)` batches to the existing `CatalogWriter.submit()`; only ever hand the writer the one connection returned by `open_catalog` (see `catalog/writer.py` module docstring).

### Silent empty rule pack on load failure

**What happens:** treating a missing/malformed `config/<name>.toml` rule pack as "no rules" (empty `sections`) and continuing.
**Why it's wrong:** junk/bundle/sensitive rule packs are load-bearing correctness inputs — a silently empty junk pack would stage garbage as if reviewed, and a silently empty bundle pack would defeat atomicity guarantees (FR-S6/FR-S7).
**Do this instead:** `config.load_rule_pack` always raises `RulePackError` on any load failure (fail-closed, T-02-01); callers propagate it rather than catching-and-defaulting (`src/diskarchiver/config.py:104-113`).

## Error Handling

**Strategy:** two-tier — a `click.ClickException` boundary at the command layer translates every anticipated user/environment error (missing binding, SMART prefail, destination unreachable, write failure) into a clean non-zero exit with an actionable message; anything unanticipated propagates as a real traceback (deliberately, so bugs are never masked as clean user errors).

**Patterns:**
- Command modules validate preconditions early and `raise click.ClickException(...)` with a message referencing the exact remediation command (e.g. "run 'attach <path> --confirm {slug}' first").
- Mid-pipeline destination failures (`SQLITE_FULL`/`SQLITE_IOERR` while writing) are caught around the pipeline call, the generation is marked `interrupted` (not left stranded `running`), an audit event is emitted, and a `click.ClickException` is raised — never a raw sqlite3 traceback (`src/diskarchiver/commands/scan.py:174-213`).
- Per-file errors (unreadable file, stat failure) are recorded as durable `files.error` rows and counted, never raised — an isolated file fault does not abort a multi-hour scan (FR-S4).
- The `CatalogWriter` captures any exception from its thread (`self._error`) and re-raises it to the next `submit()`/`close()` caller instead of hanging — producers never block forever on a dead writer (NFR-2 liveness).

## Cross-Cutting Concerns

**Logging:** structured audit trail only (no general-purpose app logger) — `events.emit()` dual-writes an `events` SQLite row and a JSONL line (`<catalog-stem>.events.jsonl`) inside the same transaction as the mutation it explains (FR-R2). User-facing progress/status output goes through `click.echo`/`click.progressbar`, not a logging framework.

**Validation:** SQL is always parameterized (`?` placeholders), never string-interpolated (ASVS V5, enforced convention referenced throughout module docstrings, e.g. `disposition/decisions.py:18-19`). LLM output is validated against the single FR-C4 schema (`llm/schema.py`/`llm/validate.py`) with a parse→repair→single→review retry ladder (`llm/retry.py`) rather than trusting raw model output.

**Authentication:** not applicable — single-user local CLI tool, no network-facing auth surface. The one "trust boundary" enforced in code is the LLM local-only guard (`llm/__init__.py:_assert_local`), which rejects any provider host outside `{localhost, 127.0.0.1, ::1}`.

---

*Architecture analysis: 2026-07-09*
