# Phase 3: Classification (M2) - Pattern Map

**Mapped:** 2026-07-07
**Files analyzed:** 22 (19 new · 3 modified)
**Analogs found:** 18 with a strong in-repo analog / 22 · 4 are genuinely NEW surface (the `llm/` provider layer)

> This phase reuses the Phase 1–2 machinery almost wholesale. Only the `llm/` provider
> layer is a net-new subsystem, and even it has a clear structural precedent (the
> `Platform` ABC + `get_platform()` factory). Every catalog write, every CLI verb,
> every config load, and the keep-dominance disposition composition already exist and
> should be **extended, not reinvented** (R-OQ2 extend-never-migrate).

---

## File Classification

| New/Modified File | Role | Data Flow | Closest Analog | Match Quality |
|-------------------|------|-----------|----------------|---------------|
| `src/diskarchiver/classify/placement_rules.py` | rule-engine/service | transform → CRUD-write | `disposition/rules.py` | exact |
| `src/diskarchiver/classify/provenance.py` | query/service | request-response (read) | `dedup/reports.py` | exact |
| `src/diskarchiver/classify/tree_verdict.py` | service | transform (SQL derive) | `disposition/rules.py` `KEEP_DOMINANCE_SQL` + `decisions.materialize_skips` | exact |
| `src/diskarchiver/classify/pilot.py` | orchestrator/service | batch | `commands/approve.py` (per-group loop) + `dedup/reports.py` (scoring queries) | role-match |
| `src/diskarchiver/llm/protocol.py` | interface (Protocol) | — | `platform/base.py` (`Platform` ABC) | role-match (NEW) |
| `src/diskarchiver/llm/schema.py` | utility | transform (pure) | *(no analog)* | NEW |
| `src/diskarchiver/llm/prompt.py` | utility | transform (pure) | `config.py` `RulePack.content_hash` (BLAKE3 versioning) | partial |
| `src/diskarchiver/llm/batch.py` | service | batch/transform | *(no analog)* | NEW |
| `src/diskarchiver/llm/retry.py` | service | transform (policy) | *(no analog)* | NEW |
| `src/diskarchiver/llm/estimate.py` | service/utility | transform (arithmetic) | `dedup/reports.py` (pure read→dict) | partial |
| `src/diskarchiver/llm/validate.py` | utility | transform (pure) | `disposition/rules.py` `skip()` closed-vocab guard | partial |
| `src/diskarchiver/llm/adapters/openai_compat.py` | adapter | request-response (HTTP) | `platform/macos.py` (concrete adapter) | role-match (NEW) |
| `src/diskarchiver/llm/adapters/ollama_native.py` | adapter | request-response (HTTP) | `platform/macos.py` | role-match (NEW) |
| `src/diskarchiver/llm/adapters/mock.py` | adapter/test-double | transform | `platform/linux.py` (degrade-default skeleton) | partial |
| `src/diskarchiver/vision/thumbnails.py` | service | file-I/O (CAS read → sidecar write) | `cas/store.py` | role-match |
| `src/diskarchiver/vision/classify.py` | service | request-response (LLM) | *(reuses `llm/` protocol)* | NEW |
| `src/diskarchiver/feedback/miner.py` | query/service | request-response (read) | `dedup/reports.py` | exact |
| `src/diskarchiver/commands/classify.py` | command | request-response | `commands/approve.py` + `commands/ingest.py` | exact |
| `src/diskarchiver/commands/estimate.py` | command | request-response | `commands/dupes.py` | exact |
| `src/diskarchiver/commands/export.py` | command | request-response (read → JSON/CSV) | `commands/dupes.py` (`--json` branch) | exact |
| `src/diskarchiver/cli.py` (MODIFY) | route | — | itself (existing verb wiring) | exact |
| `config/categories.{yaml→toml}` (MODIFY) | config | — | `config/junk.toml` / `bundles.toml` | exact |
| `src/diskarchiver/catalog/migrations.py` (+ optional new `schema_*.sql`) (MODIFY) | migration | — | `catalog/migrations.py` + `schema_m1.sql` | exact |

---

## Pattern Assignments

### `src/diskarchiver/classify/placement_rules.py` (rule-engine, transform → CRUD-write)

**Analog:** `src/diskarchiver/disposition/rules.py` — this is the direct sibling. The
Tier-1 placement engine is `rules.py` with `stage='placement'` and a category drawn
from `categories.toml`'s `tier1_category_map` instead of the skip vocabulary.

**Closed-vocabulary guard** (`rules.py:47-55`) — mirror this for the nine-bucket
taxonomy so an invented top-level bucket can never reach `classifications.category`:
```python
def skip(reason: str) -> str:
    if reason not in SKIP_REASONS:
        raise ValueError("unknown disposition skip reason: " + repr(reason))
    return "skip:" + reason
```

**Deterministic precedence for competing rules** (`rules.py:58-67`, `_REASON_ORDER`
at `44`) — placement needs the same fixed-order tie-break when several kind→bucket
rules could fire on one object.

**Pure directory classifier over injected rows** (`rules.py:100-134`,
`classify_directory`) — the placement rule funcs must stay pure/catalog-only
(no OS calls, no source reads); `is_in_backup_tree`-style context is passed in.

**Upsert SQL + provenance convention** (`rules.py:202-212`):
```python
_CLASSIFICATION_UPSERT_SQL = (
    "INSERT INTO classifications "
    "(hash, stage, tier, source, category, confidence, input_digest, status, created_at) "
    "VALUES (?, 'disposition', 'rule', ?, ?, NULL, NULL, 'proposed', ?) "
    "ON CONFLICT(hash, stage, tier, source) DO UPDATE SET "
    "category=excluded.category, status='proposed', created_at=excluded.created_at"
)
_DISPOSITION_DELETE_SQL = (
    "DELETE FROM classifications WHERE hash=? AND stage='disposition' AND tier='rule'"
)
```
For placement: `stage='placement'`, add `dest_suggestion` to the column list, keep
`tier='rule'`, `source='rule:<id>'`. **Copy the DELETE-then-UPSERT ordering** so a
changed verdict never accretes a second row.

**Write discipline** (`rules.py:265-402`, `compose_object_dispositions`) — do all
reads on `conn` while the writer queue is idle, stage per-object rows in Python, then
submit the mutating writes **last** through the single `CatalogWriter` (`DELETE` batch
then `UPSERT` batch — submission order is preserved within a flush). Emit the audit
event before submitting writes.

---

### `src/diskarchiver/classify/provenance.py` (query, FR-Q4 request-response)

**Analog:** `src/diskarchiver/dedup/reports.py` — the exact convention: module-level
named SQL constants + small functions mapping cursor rows to dicts, taking an
already-open read-only connection, `SELECT`-only.

**Named-SQL + row→dict + hex-encode pattern** (`reports.py:33-40`, `197-232`):
```python
_BASENAME = "REPLACE(path, RTRIM(path, REPLACE(path, '/', '')), '')"

def _hexit(value: object) -> object:
    if isinstance(value, (bytes, bytearray)):
        return value.hex()
    return value
```
FR-Q4 aggregates ranked parent-directory names per `hash` over `v_object_locations`
(`schema_m1.sql:113-121`) / `files` grouped by hash — the parent-dir split is done in
Python (see `rules.py:87-91` `_parent_and_name`) to keep SQL portable, exactly as
`reports.py` computes basenames. No source reads (DD-2/FR-P5).

---

### `src/diskarchiver/classify/tree_verdict.py` (service, Q-20 SQL-derive)

**Analog:** `disposition/rules.py:174-200` (`KEEP_DOMINANCE_SQL`) **and**
`disposition/decisions.py:138-219` (`materialize_skips`). Q-20 tree→object
propagation is a *strict specialization* of existing keep-dominance — **reuse the
machinery, do not write a new algorithm.**

**Keep-dominance with the two absolute overrides** (`rules.py:174-200`) — the CASE
that force-keeps `objects.sensitive=1` (FR-S11) and
`tree_instances.kind='backup:time-machine'` (FR-C10) is the D3-04 upstream filter
expressed in SQL; the Tier-2 tree verdict extends the *sighting-verdict source*, the
composition and overrides are unchanged:
```sql
WITH resolved AS (
    SELECT sv.hash AS hash,
        CASE
            WHEN o.sensitive = 1 THEN 'keep'
            WHEN f.tree_instance_id IN (
                SELECT id FROM tree_instances WHERE kind = 'backup:time-machine'
            ) THEN 'keep'
            ELSE sv.verdict
        END AS resolved_verdict,
        sv.rule_id AS rule_id
    FROM sighting_verdicts sv
    JOIN files f ON f.id = sv.file_id
    JOIN objects o ON o.hash = sv.hash
)
SELECT hash, SUM(CASE WHEN resolved_verdict='keep' THEN 1 ELSE 0 END) AS keep_count, ...
GROUP BY hash
```

**Per-object keep-dominance loop with sensitive/TM short-circuit**
(`decisions.py:189-206`) — the "any keep-worthy/outside sighting ⇒ keep" logic that
makes a false-skip structurally impossible. Copy the `all_skip` break-on-sensitive/TM
shape.

---

### `src/diskarchiver/classify/pilot.py` (orchestrator, batch)

**Analog:** `commands/approve.py:142-189` (per-group atomic loop, resumable) for the
run structure; `dedup/reports.py` for the scoring/reliability-curve queries.

**Per-unit atomic commit for resumability** (`approve.py:164-170`) — the pilot runs
batch-by-batch, each batch its own record+event+commit so an interrupted run resumes
from the last completed batch (NFR-2), mirroring the per-group commit here and the
per-drive commit in `scan.py`.

---

### `src/diskarchiver/llm/protocol.py` (interface — NEW surface)

**No direct analog — this is the net-new NFR-11 subsystem.** Closest structural
precedent: `src/diskarchiver/platform/base.py`.

**Adapter-interface + factory precedent** (`platform/base.py:144-161` ABC,
`493-507` `get_platform()` factory):
```python
class Platform(ABC):
    @abstractmethod
    def volume_identity(self, mount: str) -> VolumeIdentity: ...

def get_platform() -> Platform:
    if sys.platform == "darwin":
        from .macos import MacOSPlatform
        return MacOSPlatform()
    ...
```
Follow this exactly: define the `Provider` interface (`probe()` / `classify_batch()` /
`estimate_run()`), select the concrete adapter by **config only** (NFR-11 / D3-02 —
no `if model == "qwen"` branches), and lazy-import the concrete adapter in the factory.
Use `typing.Protocol` (per RESEARCH Pattern 1) rather than `ABC` if structural typing
is preferred, but the base's `@dataclass(frozen=True)` result objects
(`platform/base.py:34-66`, e.g. `Capabilities` mirrors `SmartResult`/`VolumeIdentity`)
are the shape to copy.

**Graceful-degrade defaults precedent** (`platform/base.py:225-233`,
`probe_birthtime_settable` returns `False` — the fail-safe default) — the capabilities
probe should default `enforces_grammar=False` (⇒ parse-repair downgrade, D3-05/Pitfall 8)
so an un-probed endpoint can never be assumed to enforce.

---

### `src/diskarchiver/llm/adapters/{openai_compat,ollama_native,mock}.py` (adapters — NEW)

**Analog:** `platform/macos.py` (concrete adapter overriding the ABC) and
`platform/linux.py`/`windows.py` (skeletal degrade-default adapters — the shape for
`mock.py`). Each adapter is local-only (DD-12 / V9): assert non-localhost hosts are
rejected at config validation (RESEARCH Security Domain). HTTP is stdlib
`urllib.request` (zero-new-dep, RESEARCH Standard Stack). `mock.py` is the
deterministic malformed-injection double for the NFR-11 UT — model it on the
degrade-default skeleton adapters.

---

### `src/diskarchiver/llm/schema.py` / `validate.py` (utility — schema→GBNF/JSON-schema)

**Analog for the validator's closed-enum guard:** `disposition/rules.py:47-55`
(`skip()`) — the flat closed-enum schema is validated the same "reject anything outside
the vocabulary" way. `schema.py` (single FR-C4 source → GBNF + JSON-schema) is a pure
transform with no repo analog (NEW). Keep the validator ~30 lines, zero-dep (RESEARCH:
no `jsonschema`/`pydantic`).

---

### `src/diskarchiver/llm/prompt.py` (utility — templates + prompt_version)

**Analog for the versioning hash:** `config.py:96-171` (`RulePack.content_hash`).
The `prompt_version` = `disp-v<n>`/`place-v<n>` + short BLAKE3 over the *rendered*
template is the same content-hash-of-bytes pattern already used for rule packs:
```python
content_hash = blake3.blake3(raw).hexdigest()   # config.py:154
```
Reuse `blake3` (DD-4) — never a second hash lib. A new hash ⇒ existing rows
`superseded` (see the supersede SQL in `decisions.py:124-127`).

---

### `src/diskarchiver/llm/estimate.py` (service — FR-C8 estimator)

**Analog:** `dedup/reports.py` — pure read→dict arithmetic over the catalog; the
hard-cap refusal is a plain `ValueError`/`ClickException` gate. No I/O beyond reading
counts; tokens/s comes from the provider `probe()`.

---

### `src/diskarchiver/vision/thumbnails.py` (service, file-I/O)

**Analog:** `cas/store.py` — reads bytes from the CAS (`cas_object_path`,
`store.py:75-78`), **never the source drive** (FR-P5/DD-2), and writes sidecars under
the destination via a method-style open (the sanctioned NFR-1 write idiom, see
`platform/base.py:99-111` `_write_probe` and `events.py:103-105`). The
`objects.thumb` flag already exists (`schema_m1.sql:47`) to record presence.

---

### `src/diskarchiver/feedback/miner.py` (query, FR-C7)

**Analog:** `dedup/reports.py` — the miner is a read-only query over
`classifications WHERE tier='manual'` (human-approved corrections). No new table
required (RESEARCH A6); if an exemplar store is wanted, add a new
`CREATE ... IF NOT EXISTS` table via a migration (see below).

---

### `src/diskarchiver/commands/{classify,estimate,export}.py` (commands)

**Analog:** `commands/approve.py` (mutating verb) for `classify`; `commands/dupes.py`
(read-only report verb with `--json`) for `estimate` and `export`.

**Read-only report verb shape** (`dupes.py:107-133`):
```python
def run(config_path: str | None, json_output: bool = False) -> list[str]:
    cfg, rw = open_catalog(config_path)
    rw.close()
    conn = db.connect_readonly(cfg.catalog_path)   # never blocks the writer
    try:
        ...   # delegate to pure report functions
    finally:
        conn.close()
    if json_output:
        return [json.dumps({...})]
    return _render(...)
```
Plain aligned-table renderer to copy verbatim (`dupes.py:24-28`):
```python
def _table(headers, rows):
    grid = [headers, *rows]
    widths = [max(len(r[i]) for r in grid) for i in range(len(headers))]
    return ["  ".join(r[i].ljust(widths[i]) for i in range(len(headers))) for r in grid]
```

**Mutating verb shape** (`approve.py:142-189`) for `classify`: `open_catalog`,
resolve args, loop with per-unit `events.emit` + `conn.commit()`, `finally: conn.close()`.

**Every command returns `list[str]` and raises `click.ClickException` on user error**
(`commands/__init__.py:1-9`); `open_catalog` (`commands/__init__.py:21-29`) loads
config + migrates the catalog.

---

### `src/diskarchiver/cli.py` (MODIFY — wire new verbs)

**Analog:** the existing verb registrations in the same file. Copy the `ingest`
(`cli.py:120-133`) and `report` (`cli.py:179-197`) blocks: `@main.command()`,
`@click.argument`/`@click.option("--json", ...)`, lazy `from .commands import X as impl`,
`_echo(impl.run(ctx.obj[CONFIG_OBJ_KEY], ...))`. Add `classify`, `estimate`, `export`.

---

### `config/categories.{yaml→toml}` (MODIFY — D2-22 format alignment)

**Analog:** `config/junk.toml` / `config/bundles.toml` / `config/sensitive.toml`
(all TOML, loaded by `config.load_rule_pack`). **Recommend converting
`categories.yaml` → `categories.toml`** (RESEARCH A4 / discretion) so it loads through
the existing versioned `load_rule_pack()` (`config.py:132-171`) with zero new deps —
no YAML loader. Content unchanged: `tier1_category_map` (`categories.yaml:37-48`),
`tree_root_markers`, `date_plausibility`, `sidecars`, extension→kind maps become TOML
tables/arrays. **Do not add a schema change** — this is a config file, not the catalog.

---

### `src/diskarchiver/catalog/migrations.py` (MODIFY — only if a new table is needed)

**Analog:** `catalog/migrations.py` + `catalog/schema_m1.sql`. The core needs **no
schema change** — `classifications` already has the full FR-C5 shape
(`schema_m1.sql:51-68`). If an exemplar/prompt_version registry is added (D3-07/Q-19
planner call), append a migration `(4, _migration_004_...)` to `_MIGRATIONS`
(`migrations.py`) pointing at a new `schema_*.sql` with **`CREATE ... IF NOT EXISTS`
only** (extend-never-migrate, R-OQ2 — mirror the `_migration_002`/`_003` comments).

---

## Shared Patterns

### Catalog writes — single CatalogWriter, parameterized ON CONFLICT upsert
**Source:** `catalog/writer.py:31-76` (`CatalogWriter.submit`), `disposition/rules.py:202-208`
**Apply to:** `classify/placement_rules.py`, `classify/tree_verdict.py`, `llm/` result-writing, `commands/classify.py`
All classification rows go through the **one** writer thread; SQL is a module-level
constant with bound params (ASVS V5); idempotency is the `ON CONFLICT(hash, stage,
tier, source)` upsert. Never open a second write connection (`catalog/db.py:24-37`).
`source = 'rule:<id>'` (Tier-1) / `f"{model}+{prompt_version}"` (Tier-2). Retries reuse
the same `input_digest`, so the upsert is a safe re-write (Pitfall 6).

### Read paths — read-only WAL connection, never block the writer
**Source:** `catalog/db.py:40-46` (`connect_readonly`), `commands/dupes.py:111-120`
**Apply to:** `classify/provenance.py`, `llm/estimate.py`, `feedback/miner.py`, `commands/estimate.py`, `commands/export.py`
Open `db.connect_readonly(cfg.catalog_path)`, `SELECT`-only, `finally: conn.close()`.

### Audit event — dual-write inside the mutating transaction
**Source:** `events.py:58-79` (`emit`)
**Apply to:** every mutating classification op (`classify`, pilot batches, Tier-2 disposition)
```python
events.emit(conn, "classify-batch", subject, {"objects": n, ...})
# ...submit writes...  conn.commit()   # event atomic with the mutation (FR-R2/DD-7)
```
Emit the event **before** `conn.commit()`; use `events.utc_now()` for `created_at`.

### Supersede-on-change — newest verdict wins, older → `superseded`
**Source:** `disposition/decisions.py:94-135` (`record_decision`, `_MANUAL_SUPERSEDE_SQL`, `_MANUAL_UPSERT_SQL`)
**Apply to:** Tier-2 rows on a new `prompt_version` (Pitfall 5), Tier-1 re-runs, cross-tier resolution `manual > llm > rule` (§8.6.1)
```python
_MANUAL_SUPERSEDE_SQL = (
    "UPDATE classifications SET status='superseded' "
    "WHERE hash=? AND stage='disposition' AND tier='manual' AND status='approved'"
)
```
A rules/LLM re-run **never** overrides a `manual` or approved-`llm` row.

### Config loading — versioned rule-pack loader, fail-closed
**Source:** `config.py:84-171` (`RulePackError`, `RulePack`, `load_rule_pack`)
**Apply to:** loading `categories.toml`, `taxonomy.md`, any exemplar overlay
Reuse `load_rule_pack("categories")` for the FR-C2 seed; it surfaces `version` +
BLAKE3 `content_hash` for catalog versioning and **fails closed** (never returns an
empty pack). The `taxonomy.md` §12.1 block is rendered byte-identically into the prompt
and its hash feeds `prompt_version`.

### Purity discipline — pure functions over injected rows
**Source:** `disposition/rules.py:100-160`, `disposition/decisions.py:56-91`
**Apply to:** `classify/placement_rules.py`, `classify/tree_verdict.py`, `llm/schema.py`, `llm/validate.py`, `llm/retry.py` (policy)
Decision logic takes injected data and returns values (no DB, no OS, no source read),
so it is unit-testable against fixtures and the mock provider — the whole `llm/`
machinery is buildable/testable with **no real model** (RESEARCH Wave 0).

### No source writes — CAS reads + method-style destination opens only
**Source:** `cas/store.py:75-161`, `platform/base.py:99-111`, `events.py:103-105`
**Apply to:** `vision/thumbnails.py`, any placement-excerpt read
Placement excerpts and thumbnails read from `cas_object_path(...)`; sidecars/logs write
under the destination via `Path(p).open("wb")` (the sanctioned NFR-1 idiom the static
no-source-write audit permits). Never derive a write path from a source path.

---

## No Analog Found

Files with no close in-repo match — planner should follow RESEARCH.md patterns
(Patterns 1–5, Code Examples) rather than an existing file:

| File | Role | Data Flow | Reason |
|------|------|-----------|--------|
| `src/diskarchiver/llm/schema.py` | utility | transform | No schema→GBNF/JSON-schema generator exists; single-source pattern is net-new (RESEARCH Pattern 2). |
| `src/diskarchiver/llm/batch.py` | service | batch | No token-budget packer precedent (RESEARCH Q-18). |
| `src/diskarchiver/llm/retry.py` | service | policy | No parse→repair→single→review ladder precedent (RESEARCH Q-17). |
| `src/diskarchiver/llm/adapters/*.py` | adapter | HTTP request-response | Structural precedent is `platform/*` (adapter+factory) but the HTTP-to-local-LLM body is new (RESEARCH Code Examples). |
| `src/diskarchiver/vision/classify.py` | service | request-response | New vision path; reuses the `llm/` protocol but has no classification-over-thumbnails analog. Keep de-scopable (D3-08). |

> All of the above are the `llm/`/`vision/` NEW surface. They still obey the Shared
> Patterns (single writer, read-only reads, events, purity, no source writes) — only
> their *core body* lacks an in-repo template.

---

## Metadata

**Analog search scope:** `src/diskarchiver/` (all subpackages), `config/`, `catalog/*.sql`
**Files scanned:** rules.py, decisions.py, writer.py, db.py, migrations.py, schema_m1.sql,
config.py, events.py, cas/store.py, platform/base.py, commands/{__init__,dupes,approve}.py,
cli.py, dedup/reports.py, scan/signals.py, config/categories.yaml (16 read in full/targeted)
**Pattern extraction date:** 2026-07-07
