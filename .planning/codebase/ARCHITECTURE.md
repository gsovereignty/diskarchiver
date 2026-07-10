<!-- refreshed: 2026-07-10 -->
# Architecture

**Analysis Date:** 2026-07-10

## System Overview

```text
┌─────────────────────────────────────────────────────────────────────────┐
│                         CLI (click group)                                │
│                         `src/diskarchiver/cli.py`                        │
│  register / attach / scan / status / capture / ingest / preflight-dest / │
│  dupes / estimate / report / export / classify / pilot / approve /       │
│  reject / snapshot                                                       │
└───────────────┬───────────────────────────────────────────────────────────┘
                │  each verb: `from .commands import <verb> as impl; impl.run(...)`
                ▼
┌─────────────────────────────────────────────────────────────────────────┐
│                    Commands (one module per verb)                        │
│                    `src/diskarchiver/commands/*.py`                      │
│  Thin orchestration only: `open_catalog()` -> call feature package(s) -> │
│  `events.emit()` -> `conn.commit()` -> return list[str] of output lines  │
└───────────────┬───────────────────────────────────┬─────────────────────┘
                │                                    │
                ▼                                    ▼
┌───────────────────────────────┐   ┌──────────────────────────────────────┐
│   Feature packages (pure /     │   │   Platform boundary (DD-11)          │
│   catalog-only business logic) │   │   `src/diskarchiver/platform/`       │
│                                 │   │   base.py (ABC) / macos.py (full) /  │
│  scan/       — walk+hash+sniff │   │   linux.py, windows.py (skeletal)    │
│  selection/  — Tier-1 keep/skip│   └──────────────────────────────────────┘
│  classify/   — Tier-1/2 placemt│
│  cas/        — CAS staging     │   ┌──────────────────────────────────────┐
│  dedup/      — dedup reports   │   │   LLM provider layer (NFR-11)        │
│  feedback/   — FR-C7 mining    │   │   `src/diskarchiver/llm/`            │
│  vision/     — optional vision │   │   protocol.py (Provider contract) +  │
└───────────────┬─────────────────┘   │   adapters/ (mock, openai_compat,   │
                │                     │   ollama_native) — LOCAL-ONLY guard  │
                ▼                     └──────────────────────────────────────┘
┌─────────────────────────────────────────────────────────────────────────┐
│              Catalog (single source of truth, DD-1)                      │
│              `src/diskarchiver/catalog/`                                 │
│  db.py (connection factory, WAL) -> migrations.py (forward-only) ->      │
│  writer.py (ONE writer thread, batched commits) -> schema*.sql           │
│  events.py (dual-write audit: `events` table + `<catalog>.events.jsonl`) │
└───────────────┬───────────────────────────────────┬─────────────────────┘
                │                                    │
                ▼                                    ▼
┌───────────────────────────────┐   ┌──────────────────────────────────────┐
│  catalog.sqlite (WAL)          │   │  Destination filesystem               │
│  one file, single writer       │   │  staging/objects/<hex[:2]>/<hex>      │
│                                 │   │  (content-addressed, atomic rename)   │
└───────────────────────────────┘   └──────────────────────────────────────┘
```

## Component Responsibilities

| Component | Responsibility | File |
|-----------|----------------|------|
| CLI group | Parses argv, resolves `--config` override, dispatches to `commands` | `src/diskarchiver/cli.py` |
| Commands | One `run(config_path, ...) -> list[str]` per verb; orchestration only | `src/diskarchiver/commands/*.py` |
| Config loader | TOML overlay onto baked defaults; loads versioned rule packs | `src/diskarchiver/config.py` |
| Catalog connection factory | WAL PRAGMAs, RW vs read-only connections | `src/diskarchiver/catalog/db.py` |
| Schema migrations | Forward-only, keyed on `PRAGMA user_version` | `src/diskarchiver/catalog/migrations.py` |
| Catalog writer | The ONE write connection; batches `(sql, rows)` by count/time | `src/diskarchiver/catalog/writer.py` |
| Audit events | Dual-write: `events` table row + JSONL line, same transaction | `src/diskarchiver/events.py` |
| Scan pipeline | Read-only walk + BLAKE3 hash + inline MIME/EXIF signal capture | `src/diskarchiver/scan/pipeline.py`, `src/diskarchiver/scan/capture.py` |
| Walk | Deterministic byte-lex recursive filesystem walk | `src/diskarchiver/scan/walk.py` |
| Health monitor | SMART tri-state + read-latency retry-storm halt (per-drive) | `src/diskarchiver/scan/health.py` |
| Exclude matcher | Path-exclusion patterns (still enumerated, never hashed) | `src/diskarchiver/scan/exclude.py` |
| CAS store | Write-path-verified, atomic-rename object store | `src/diskarchiver/cas/store.py` |
| CAS tee pool | Bounded destination-write worker pool shared across drives | `src/diskarchiver/cas/tee.py` |
| Selection engine | Tier-1 keep/skip vocabulary, directory verdicts, keep-dominance | `src/diskarchiver/selection/rules.py` |
| Sensitive detector | Wallet/mnemonic detection (most G1-critical detector) | `src/diskarchiver/selection/sensitive.py` |
| Gate-1 ledger | Directory-decision approve/reject cascade | `src/diskarchiver/selection/decisions.py` |
| Tier-1 placement | Deterministic placement into the 9-bucket taxonomy | `src/diskarchiver/classify/placement_rules.py` |
| Tier-2 orchestration | LLM selection-tree + placement-remainder passes | `src/diskarchiver/classify/tier2.py` |
| Coverage/taxonomy-fit | Read-only FR-C2/D3-12 reporting queries | `src/diskarchiver/classify/coverage.py` |
| Label-free M2 gate | Coverage + taxonomy-fit + zero-unreviewed-skip + rule-agreement scorer | `src/diskarchiver/classify/pilot.py` |
| LLM provider factory | Selects adapter from config; local-only host guard | `src/diskarchiver/llm/__init__.py` |
| LLM Provider protocol | `probe` / `classify_batch` / `estimate_run` contract | `src/diskarchiver/llm/protocol.py` |
| Retry ladder | parse→repair→single→review, never drops/duplicates | `src/diskarchiver/llm/retry.py` |
| Platform adapter | The ONLY OS boundary (mount, SMART, volume identity) | `src/diskarchiver/platform/base.py`, `macos.py` |
| Dedup reports | Cross-drive duplicate factor + novelty queries | `src/diskarchiver/dedup/reports.py` |
| Feedback miner | Mines manual corrections into few-shot exemplars | `src/diskarchiver/feedback/miner.py` |
| Vision slice | Optional, de-scopable thumbnail + coarse image routing | `src/diskarchiver/vision/classify.py`, `thumbnails.py` |

## Pattern Overview

**Overall:** Layered pipeline architecture around a single embedded SQLite
catalog acting as the system of record (DD-1). A `click` CLI is a thin dispatch
shell over one-module-per-verb command handlers, which call into pure/catalog-only
feature packages. There is no web framework, no ORM, no service boundary — this
is a single-process, single-user CLI tool with concurrency internal to one run
(thread pool for I/O-bound drive scanning, one dedicated writer thread for all
SQLite writes).

**Key Characteristics:**
- **Single-writer discipline (SPEC §11.1):** exactly one `sqlite3.Connection` is
  ever opened for writes per process; it is handed to one
  `CatalogWriter` (`src/diskarchiver/catalog/writer.py`) thread. All feature
  packages funnel writes through `writer.submit(sql, rows)` — never a second
  write connection. Readers use separate read-only WAL connections
  (`db.connect_readonly`) that never block the writer.
- **Catalog-as-checkpoint resume:** no separate journal/checkpoint file. A
  committed batch row IS the checkpoint; a `kill -9` costs at most one
  in-flight uncommitted batch (batched at 500 rows / 5s, whichever first).
- **Fail-closed on correctness-critical inputs, fail-safe on capability probes:**
  rule packs (`config.load_rule_pack`) raise `RulePackError` rather than
  silently degrading to empty; unfamiliar disk-health/LLM-capability signals
  default to the conservative branch (e.g. `enforces_grammar=False`,
  SMART `unavailable` never maps to healthy).
- **Closed vocabularies enforced in code, not just in the DB schema:**
  `selection/rules.py`'s `SKIP_REASONS` and `classify/placement_rules.py`'s
  `NINE_BUCKETS` refuse any value outside the frozen set before it can reach
  `classifications.category`.
- **One filesystem, atomic rename, never a second copy** (DD-3): `staging/`,
  `INGEST/`, and `archive/` are required to share a filesystem so
  materialization into the CAS is `os.replace`, never copy+verify+copy again.
- **Platform is the only OS seam (DD-11):** `scan/`, `selection/`, `catalog/`,
  `cli.py` never call `diskutil`/`smartctl`/OS-specific stat quirks directly;
  everything routes through the `Platform` ABC (`platform/base.py`) resolved
  lazily via `commands.resolve_platform()`.
- **Local-only LLM boundary (DD-12/NFR-11):** `llm.get_provider()` is the single
  factory; it rejects any provider configured against a non-loopback host
  before importing the concrete adapter. Concrete providers never read the CAS
  or a source path directly — callers assemble item data upstream.
- **Fused vs. separate write paths (D2-10/D2-12/D2-13):** `capture` (single
  read: hash + tee into CAS) is the fast campaign path; `scan` (hash only) +
  `ingest` (separate CAS staging) is the fallback/index-only path used when no
  destination is reachable. Both converge on the same `objects`/`classifications`
  schema so downstream classify/dedup/report logic is path-agnostic.

## Layers

**CLI layer:**
- Purpose: argv parsing, help text, `--config` resolution
- Location: `src/diskarchiver/cli.py`
- Contains: one `@main.command()` function per verb; each imports its `commands`
  module lazily inside the function body (avoids import cost/cycles for unused
  verbs) and echoes the returned `list[str]`
- Depends on: `diskarchiver.commands.*`, `diskarchiver.config`
- Used by: the `diskarchiver` console-script entry point (`pyproject.toml`
  `[project.scripts]`)

**Commands layer:**
- Purpose: orchestrate one verb end-to-end: resolve catalog/config, call feature
  packages in the right order, wrap the DB writer lifecycle, emit an audit event,
  commit, and render human/`--json` output
- Location: `src/diskarchiver/commands/`
- Contains: `run(config_path, ...) -> list[str]` per module; raises
  `click.ClickException` for user errors (never a raw traceback)
- Depends on: `catalog/`, feature packages (`scan`, `selection`, `classify`,
  `cas`, `dedup`, `llm`, `vision`, `feedback`), `platform` (via
  `commands.resolve_platform()`)
- Used by: `cli.py` only

**Catalog layer:**
- Purpose: single source of truth (DD-1); connection management, schema,
  single-writer serialization, audit trail
- Location: `src/diskarchiver/catalog/`, plus top-level `src/diskarchiver/events.py`
- Contains: `db.py` (connect/connect_readonly), `migrations.py` (forward-only,
  `PRAGMA user_version`-keyed), `writer.py` (the one writer thread),
  `schema*.sql` (frozen base + additive extension files)
- Depends on: stdlib `sqlite3` only
- Used by: every command and every feature package that mutates state

**Feature packages (business logic, pure or catalog-only):**
- Purpose: implement the domain rules — what to scan, what to keep/skip, where
  to place it, how to dedupe/report
- Location: `src/diskarchiver/scan/`, `selection/`, `classify/`, `cas/`,
  `dedup/`, `feedback/`, `vision/`
- Contains: deterministic rule engines, pipeline functions taking an already-open
  connection/writer, no CLI/click imports
- Depends on: `catalog.writer.CatalogWriter`, `events.emit`, config rule packs;
  `scan/` and `cas/` additionally touch the filesystem directly (read-only
  source, write-only destination)
- Used by: `commands/*`

**LLM provider layer:**
- Purpose: the ONLY Tier-2 access path (NFR-11); abstracts over local runtimes
- Location: `src/diskarchiver/llm/`
- Contains: `protocol.py` (Provider protocol + `Capabilities`), `schema.py`
  (single FR-C4 schema source), `validate.py`, `prompt.py`, `retry.py`,
  `batch.py`, `estimate.py`, `adapters/` (`mock.py`, `openai_compat.py`,
  `ollama_native.py`)
- Depends on: nothing in the archive core (no CAS reads, no source reads —
  callers assemble item data upstream)
- Used by: `classify/tier2.py`, `commands/classify.py`, `commands/estimate.py`,
  `commands/pilot.py`, `feedback/miner.py`, `vision/classify.py`

**Platform layer:**
- Purpose: the ONLY OS boundary (DD-11)
- Location: `src/diskarchiver/platform/`
- Contains: `base.py` (ABC `Platform` + value types `VolumeIdentity`,
  `SmartResult`, `ReadOnlyResult`, `TimeMachineSnapshot`, `get_platform()`
  factory), `macos.py` (complete), `linux.py`/`windows.py` (skeletal, present
  for structural NFR-12 parity)
- Depends on: OS binaries (`diskutil`, `smartctl`) on macOS
- Used by: `commands/register.py`, `attach.py`, `scan.py`, `capture.py` via
  `commands.resolve_platform()`

## Data Flow

### Primary campaign path (per drive)

1. `register <path> <description>` — capture `VolumeIdentity`, persist a
   `devices`/`drives` row (`src/diskarchiver/commands/register.py`)
2. `attach <path> --confirm <slug>` — confirm identity, persist `mount_point`
   binding, run the FR-D5 SMART gate (`src/diskarchiver/commands/attach.py`,
   `src/diskarchiver/platform/base.py`)
3. `capture <slug>` — fused single-read pipeline (`src/diskarchiver/scan/capture.py`
   → `src/diskarchiver/commands/capture.py:194`): walk → hash (BLAKE3) → sniff
   MIME/kind/EXIF → tee bytes into the CAS temp → `finalize_published_temp`
   atomic publish (`src/diskarchiver/cas/store.py:215`) → `files` row committed
   via the one `CatalogWriter`
4. Post-walk in the same command: Time Machine detection
   (`src/diskarchiver/selection/timemachine.py`) → keep-dominance selection
   composition (`src/diskarchiver/selection/rules.py::compose_object_selections`)
   → drive status `registered → scanned → classified`, each transition an
   `events.emit` row (`src/diskarchiver/commands/capture.py:288-356`)
5. `classify <slug> --tier1` — deterministic placement into the 9-bucket
   taxonomy (`src/diskarchiver/classify/placement_rules.py::place_objects_tier1`)
6. `classify <slug> --tier2` (optional) — local LLM selection-tree +
   placement-remainder pass (`src/diskarchiver/classify/tier2.py::run_tier2`)
   via the config-selected `Provider` (`src/diskarchiver/llm/__init__.py::get_provider`)
7. `approve`/`reject <selector>` — Gate-1 human review of directory-level skip
   decisions, cascading to the subtree (`src/diskarchiver/selection/decisions.py`,
   `src/diskarchiver/commands/approve.py`/`reject.py`)
8. `ingest --pending <slug>` (only when capture ran index-only, no destination
   reachable) — drains the deferred CAS tee (`src/diskarchiver/commands/ingest.py`)
9. `status` / `dupes` / `report` / `export` / `classify --coverage` — read-only
   reporting over a `connect_readonly` connection, never touching the writer

### Fallback path (no destination reachable at capture time, FR-I5/FR-I8)

1. `capture` degrades to INDEX-ONLY: hash + catalog + selection, no CAS tee;
   drive stays at `classified`, never reaches `ingested`
   (`src/diskarchiver/commands/capture.py::_resolve_mode`)
2. `preflight-dest` is run once the destination becomes reachable — probes the
   FATAL capability set and persists a pass/fail verdict
   (`src/diskarchiver/commands/preflight_dest.py`)
3. `ingest --pending <slug>` later stages the already-hashed keep set into the
   CAS via the separate `stage_object` entrypoint
   (`src/diskarchiver/cas/store.py:129`)

**State Management:**
- All durable state lives in `catalog.sqlite` (WAL mode); there is no
  in-memory session state carried between CLI invocations.
- Drive lifecycle is a linear status machine on `drives.status`:
  `registered → scanned → classified → ingested → verified`
  (`src/diskarchiver/catalog/schema.sql`).
- Every state transition is paired with an `events.emit()` call inside the same
  transaction as the mutation (`src/diskarchiver/events.py`), so the `events`
  table + `<catalog>.events.jsonl` sink are always in lockstep with committed
  state (FR-R2 completeness — no audit-trail gap).

## Key Abstractions

**Provider (LLM):**
- Purpose: front every Tier-2 local-LLM runtime behind one contract, selected
  purely by configuration
- Examples: `src/diskarchiver/llm/protocol.py` (the `Protocol`),
  `src/diskarchiver/llm/adapters/mock.py`,
  `src/diskarchiver/llm/adapters/openai_compat.py`,
  `src/diskarchiver/llm/adapters/ollama_native.py`
- Pattern: `runtime_checkable` `typing.Protocol` + a factory function
  (`get_provider`) that lazily imports the concrete adapter — never an
  `if model == ...` branch scattered through call sites

**Platform:**
- Purpose: isolate every OS-specific call behind one ABC
- Examples: `src/diskarchiver/platform/base.py` (`Platform` ABC),
  `src/diskarchiver/platform/macos.py`
- Pattern: abstract base class + `get_platform()` factory resolved at call time
  (never at import time), so tests can monkeypatch the active platform

**CatalogWriter:**
- Purpose: the single write-serialization point for the whole process
- Examples: `src/diskarchiver/catalog/writer.py`
- Pattern: bounded producer/consumer queue draining into one thread that
  commits batches by row-count OR time, whichever comes first; producers call
  `submit(sql, rows)` and never open their own write connection

**RulePack:**
- Purpose: versioned, content-hashed, fail-closed-loaded TOML rule packs
  (junk/bundles/sensitive/categories) that drive selection and placement
- Examples: `src/diskarchiver/config.py::load_rule_pack`, `config/*.toml`
- Pattern: shipped pack + optional user overlay, deep-merged; every load
  produces a `RulePack(name, version, content_hash, sections)` so the catalog
  can record exactly which rule revision produced a verdict

**Command run() function:**
- Purpose: uniform verb shape across all 16 CLI commands
- Examples: every file in `src/diskarchiver/commands/`
- Pattern: `run(config_path, *args, **kwargs) -> list[str]`; opens the catalog,
  does its work, emits an audit event, commits, closes the connection in a
  `finally` block, and raises `click.ClickException` for user-facing errors

## Entry Points

**`diskarchiver` console script:**
- Location: `src/diskarchiver/cli.py::main` (registered in `pyproject.toml`
  `[project.scripts]`)
- Triggers: invoked directly from a shell after `uv`/`pip` install
- Responsibilities: parse global `--config` option, dispatch to one of the 16
  verb functions, echo each returned output line

**`python -m diskarchiver` / `python src/diskarchiver/cli.py`:**
- Location: `src/diskarchiver/cli.py:469-470` (`if __name__ == "__main__"`)
- Triggers: direct script execution (development/debugging)
- Responsibilities: identical to the console script

## Architectural Constraints

- **Threading:** Single-writer-thread model. Each `CatalogWriter` instance owns
  exactly one background thread (`daemon=True`, named `catalog-writer`)
  draining a bounded `queue.Queue`. Concurrent drive pipelines during a
  multi-drive campaign are read/hash-parallel (I/O-bound; `ThreadPoolExecutor`
  per SPEC §7.2) but all funnel writes through the same single writer thread —
  there is never more than one `CatalogWriter` alive against a given
  connection at a time within a command's lifecycle, though a command may
  create and `close()` several in sequence (e.g. `capture.py` creates separate
  writers for the main pipeline, Time Machine detection, and selection
  composition, run one after another, never concurrently).
- **Global state:** None observed as module-level mutable singletons; rule
  pack directory resolution (`config._DEFAULT_RULE_PACK_DIR`) is a module-level
  constant computed once from `__file__`, but it is read-only.
- **Circular imports:** None observed; `commands/*.py` import feature packages,
  which import `catalog`/`events`, which have no back-reference. `cli.py`
  imports `commands.*` lazily inside each command function body specifically to
  avoid import-time cost and keep verb modules independent of one another.
- **CAS/filesystem constraint (DD-3):** `staging/`, `INGEST/`, and `archive/`
  MUST share one filesystem so `os.replace` (atomic rename) is always available
  for publish; the code does not fall back to copy+delete across filesystems.
- **Source-drive write prohibition (NFR-1/DD-5):** every source-touching
  function opens source paths `"rb"` only; grep for `open(` in `scan/`, `cas/`
  confirms no `"wb"`/`"r+b"` on a source path anywhere in the core pipeline
  (`src/diskarchiver/cas/store.py:93`, `src/diskarchiver/scan/pipeline.py:73`).

## Anti-Patterns

### Bypassing the CatalogWriter

**What happens:** Opening a second `sqlite3.connect(path, ...)` write
connection instead of going through an existing `CatalogWriter.submit()`.
**Why it's wrong:** SQLite permits exactly one writer even in WAL mode; a
second write connection reintroduces `SQLITE_BUSY` races and defeats the
batched-commit checkpoint-as-resume guarantee the whole scan/capture/classify
pipeline depends on.
**Do this instead:** Obtain or create a `CatalogWriter` for the open connection
and call `.submit(sql, rows)`; only `commands/*.py` should ever call
`catalog.db.connect()` directly (readers use `connect_readonly` instead).

### Inventing a category/reason string outside the closed vocabulary

**What happens:** Writing a `classifications.category` value not present in
`selection.rules.SKIP_REASONS` or outside `classify.placement_rules.NINE_BUCKETS`.
**Why it's wrong:** `selection/rules.py::skip()` and the Tier-1 placement path
are designed so an invented category can never reach the catalog
(T-02-04-05 / T-3-06); bypassing the helper functions and constructing the
string inline defeats that guarantee and can silently corrupt downstream
coverage/taxonomy-fit reporting.
**Do this instead:** Always go through `selection.rules.skip(reason)` or the
placement module's category-resolution helpers, which raise `ValueError` for
anything outside the frozen set.

## Error Handling

**Strategy:** User-facing errors are raised as `click.ClickException` from the
`commands/*.py::run()` functions (never a raw traceback for a known failure
mode — e.g. unknown slug, missing destination, SMART prefail without
`--accept-risk`). Internal/IO failures during a write-path operation (e.g. a
mid-capture destination write failure) are caught, the in-progress `scans` row
is marked `interrupted` with an audit event, the transaction is committed, and
then a `ClickException` is raised so the generation stays resumable.

**Patterns:**
- Per-file errors during scan/capture are captured onto the `files.error`
  column (never abort the whole walk) — see
  `src/diskarchiver/scan/pipeline.py:198` (`except OSError as exc`).
- `RulePackError` (`src/diskarchiver/config.py`) is fail-closed: a missing or
  malformed rule pack raises rather than silently degrading to an empty rule
  set, because junk/bundle rules are correctness-critical.
- `CatalogTooNewError` (`src/diskarchiver/catalog/migrations.py`) refuses to
  open a catalog whose schema version exceeds what the running tool
  understands — never a silent downgrade.
- `IntegrityError` (`src/diskarchiver/cas/store.py`) is raised on any CAS
  re-hash mismatch; the partial temp file is unlinked before raising so a
  crash never leaves a corrupt object at the final published path.
- `LLMConfigError` (`src/diskarchiver/llm/__init__.py`) fails closed for any
  unknown provider name or non-loopback host, before any adapter is imported.

## Cross-Cutting Concerns

**Logging:** No `logging` module usage observed in the core package; all
user-facing output goes through `click.echo` of the `run()` function's
returned `list[str]`. Durable audit history goes through `events.emit()`
(dual-write to the `events` SQL table and a `.events.jsonl` file beside the
catalog), which serves as the audit/observability trail rather than a
conventional log stream.

**Validation:** All SQL is parameterized (`?` placeholders) — no string
interpolation of paths/hashes/EXIF data anywhere in scan/catalog code (ASVS V5,
enforced by convention and referenced in module docstrings, e.g.
`src/diskarchiver/scan/pipeline.py:41-48`). LLM output validation is a
dedicated zero-dependency closed-enum validator
(`src/diskarchiver/llm/validate.py`) feeding a parse→repair→single→review retry
ladder (`src/diskarchiver/llm/retry.py`).

**Authentication:** Not applicable — single-user local CLI tool with no network
service surface other than the local-only outbound LLM HTTP client, which is
itself host-restricted to loopback addresses (`src/diskarchiver/llm/__init__.py::_assert_local`).

---

*Architecture analysis: 2026-07-10*
