# Phase 2: Disposition, Ingest & Dedup (M1) - Pattern Map

**Mapped:** 2026-07-07
**Files analyzed:** 30 (24 source/config + 6 test groups)
**Analogs found:** 27 / 30 (3 net-new patterns with no direct M0 analog)

All analogs live under `/Users/gareth/git/diskarchiver/src/diskarchiver/`. Line
numbers are from the M0 tree at mapping time. The planner should copy the cited
excerpts, not invent new shapes — M0 already encodes the single-writer, dual-write,
graceful-degrade, terminal-first, parameterized-SQL conventions this phase must
preserve.

---

## File Classification

| New/Modified File | Role | Data Flow | Closest Analog | Match Quality |
|-------------------|------|-----------|----------------|---------------|
| `scan/capture.py` | pipeline | streaming + file-I/O (read→hash→tee→writer) | `scan/pipeline.py` | exact (extends) |
| `cas/store.py` | service | file-I/O (temp+fsync+rename+re-hash) | `platform/macos.py` (fsync/rename idioms) + RESEARCH Pattern 2 | role-match |
| `cas/tee.py` | service | streaming (tee during hash read) | `scan/hasher.py` + `scan/pipeline.py` `_handle` | partial (new stage) |
| `cas/cleanup.py` | service | batch (orphan CAS delete) | `scan/pipeline.py` writer-submit + `events.py` | role-match |
| `disposition/rules.py` | service (pure) | transform (rows→verdict) | `scan/signals.py` (pure config-free classifier) | role-match |
| `disposition/junk.py` | service (pure) | transform | `scan/signals.py` | role-match |
| `disposition/bundles.py` | service (pure) | transform → `tree_instances` | `scan/signals.py` + `scan/walk.py` `is_dir` handling | role-match |
| `disposition/containers.py` | service (pure) | transform (zip central-dir list) | `scan/signals.py` `derive_kind`/`_ARCHIVE_MIMES` | role-match |
| `disposition/sensitive.py` | service (pure + bounded I/O) | transform + file-I/O (bounded sniff) | `scan/signals.py` + `scan/pipeline.py` `_read_header` | role-match |
| `disposition/manifest.py` | utility (terminal UX) | transform (rows→tree render + file write) | `commands/status.py` `_render_fleet` | role-match |
| `dedup/reports.py` | service (SQL) | CRUD/read (GROUP BY over index) | `commands/status.py` `_FLEET_QUERY` | exact |
| `snapshot.py` | service | file-I/O (backup()→verify→atomic-rename) | `catalog/db.py` + RESEARCH Pattern 5 | partial (new) |
| `commands/capture.py` | command | request-response | `commands/scan.py` | exact |
| `commands/ingest.py` | command | request-response | `commands/scan.py` | exact |
| `commands/preflight_dest.py` | command | request-response | `commands/status.py` + `commands/scan.py` | role-match |
| `commands/dupes.py` (+`report`) | command | request-response (table/`--json`) | `commands/status.py` | exact |
| `commands/approve.py` (+`reject`) | command | request-response (interactive Gate 1) | `commands/scan.py` + `commands/status.py` | role-match |
| `commands/snapshot.py` | command | request-response | `commands/scan.py` | role-match |
| `catalog/schema.sql` (MODIFY) | config/schema | — | self (append; see §"Shared Patterns") | exact |
| `catalog/migrations.py` (MODIFY) | migration | — | self (migration 001 → add 002) | exact |
| `config.py` (MODIFY) | config | file-I/O (load YAML rule packs) | `config.py` `load`/`_overlay` | exact (but YAML gap — see OQ-1) |
| `config/sensitive.yaml` (NEW data asset) | config | — | `config/junk.yaml`, `config/bundles.yaml` | exact |
| `platform/base.py` (MODIFY) | provider (interface) | — | `platform/base.py` `Platform` ABC | exact |
| `platform/macos.py` (MODIFY) | provider (adapter) | file-I/O + subprocess | `platform/macos.py` existing methods | exact |
| `cli.py` (MODIFY) | route | — | `cli.py` `@main.command()` verbs | exact |
| `commands/__init__.py` (MODIFY) | utility | — | `open_catalog`/`resolve_platform` | exact |
| `events.py` (REUSE, no change) | utility | — | `events.emit` dual-write | exact |
| `tests/unit/*` | test | — | (existing M0 unit tests) | role-match |
| `tests/integration/*` | test | — | (existing M0 integration tests) | role-match |
| `tests/chaos/*` | test | — | (existing M0 chaos tests) | role-match |

---

## Pattern Assignments

### `scan/capture.py` (pipeline, streaming + file-I/O)

**Analog:** `scan/pipeline.py` — `capture` is a NEW sibling to `scan_drive`, NOT a
modification of it (D2-11: `scan` stays pure read-only). Copy the whole
`scan_drive` skeleton and insert a CAS-tee stage inside the per-entry `_handle`.

**Signature + writer/skip/health scaffold to copy** (`scan/pipeline.py:89-141`):
```python
def scan_drive(
    writer, *, drive_id, scan_id, root, platform,
    cutoff_bytes=..., health_monitor=None, hash_fn=None,
    sniff_signals=True, exif_batch=None, exif_executable=None,
    skip_paths=None, progress=False, drive_label="", progress_interval_s=5.0,
) -> ScanStats:
    _hash = hash_fn if hash_fn is not None else hasher.hash_file
    stats = ScanStats(); skip = skip_paths or frozenset()
```
`capture_drive` keeps this exact parameter shape and adds `cas_store`, `tee_pool`,
and the loaded rule set. Preserve `hash_fn` injection — the fault-injection tests
depend on it.

**The hash + inline-signal core to extend with a tee** (`scan/pipeline.py:166-202`):
```python
elif entry.is_regular:
    t0 = time.perf_counter(); errno = None
    try:
        digest = _hash(entry.abs_path, entry.size, cutoff_bytes)
        stats.bytes_hashed += entry.size
    except OSError as exc:                       # FR-S4: record, never abort
        error = f"errno={exc.errno}: {exc.strerror}"; errno = exc.errno
        stats.errors += 1
    latency_s = time.perf_counter() - t0
    if health_monitor is not None:
        health_monitor.observe(latency_s, errno)
    if sniff_signals and error is None:
        header = _read_header(entry.abs_path)
        mime = signals.sniff_mime(header); kind = signals.derive_kind(mime, header)
        if kind == "archive": flags |= walk.FLAG_CONTAINER
```
M1 insert point (D2-10/D2-12): after the hash completes and the Tier-1 skip-rule
verdict is known, `if not skip_rule_matched: cas_store.tee(...)` and set
`FLAG_SENSITIVE` (defined already at `scan/walk.py:37`) when the sensitive sniff
hits. The tee must be broad ("anything not matching a skip rule"), discard-if-known,
and never touch the source for writing (NFR-1). **Read the source exactly once**
(G2): the same `header`/hashed bytes feed the sensitive sniff — do not re-open.

**Row submit through the single writer** (`scan/pipeline.py:203-219`) — `capture`
extends the `FILE_UPSERT_SQL` row tuple with the M1 columns
(`tree_instance_id`, `bundle_root`, `companion_group`, updated `flags`) but keeps
one `writer.submit(sql, [row])` call; never open a second write connection.

**Progress / non-TTY fallback** (`scan/pipeline.py:238-254`) — copy verbatim
(TTY → `click.progressbar`, else periodic `_emit_summary` every
`progress_interval_s`). M0 UX ethos.

---

### `cas/store.py` (service, file-I/O)

**Analog:** RESEARCH.md Pattern 2 (the SPEC §10.3 write-path protocol) + the
fsync/atomic-rename idioms already used in `events.py:103-105` (`open`/`flush`) and
the durability discipline in `catalog/writer.py`. There is **no direct M0 CAS analog**
— this is net-new mechanism, but it must obey M0 conventions:
- temp-name in the SAME final dir → `os.replace` is same-FS atomic (FR-I4);
- `out.flush(); os.fsync(out.fileno())` before rename (durability);
- re-hash FROM the destination temp with `blake3` before rename-to-final (FR-I1);
- `if os.path.exists(final): return` never-stage-known short-circuit (§11.2.1);
- raise a typed `IntegrityError` on mismatch and `os.unlink(tmp)` — partial never
  recorded `staged`.

Marking `objects.state='staged'` is a `writer.submit(...)` call inside the single
writer, exactly like `scan/pipeline.py:219` — the store computes/verifies bytes,
the writer records state.

---

### `cas/tee.py` (service, streaming)

**Analog:** `scan/hasher.py` (the BLAKE3 read) + the `_handle` hash block above.
The tee shares the single source read that produces the hash (G2 single-touch).
Bounded write pool sized to destination bandwidth, not drive count (RESEARCH Q-28) —
mirror the bounded-queue backpressure discipline of `catalog/writer.py:56-76`
(`submit` never blocks forever; observes a dead pool promptly). Net-new stage but
copy the backpressure shape.

---

### `cas/cleanup.py` (service, batch)

**Analog:** `scan/pipeline.py` (writer submit) + `events.py` (dual-write). The
teed-then-skipped orphan cleanup (D2-13) deletes CAS bytes for objects whose final
disposition is `skip`, flips `objects.state`, and emits an event — all as a writer
transaction. Copy the `events.emit(conn, kind, subject, detail)` +
`conn.commit()` sequence from `commands/scan.py:252-264`.

---

### `disposition/rules.py` · `junk.py` · `bundles.py` · `containers.py` (services, pure)

**Analog:** `scan/signals.py` — the established shape for a pure, side-effect-free,
unit-testable classifier driven by module constants (`_ARCHIVE_MIMES`,
`_DOC_MIMES`) and small functions (`sniff_mime`, `derive_kind`). Copy this style:

**Pure classifier pattern** (`scan/signals.py:138-150`):
```python
def derive_kind(mime: str | None, buffer: bytes = b"") -> str | None:
    if mime:
        major = mime.split("/", 1)[0]
        if major in ("image", "video", "audio", "text"): return major
        if mime in _ARCHIVE_MIMES: return "archive"
        ...
    return "text" if sniff_text_encoding(buffer) is not None else None
```
Disposition rules take catalog rows + loaded YAML config and return a verdict
(`keep` / `skip:<reason>`). No OS calls, no DB — the composition to object
keep-dominance is SQL (see Shared Pattern "Keep-dominance"). The G-11 guard
(junk only fires inside a recognized backup tree, ≥2 markers) lives here as a pure
predicate.

**`containers.py`** — reuse `_ARCHIVE_MIMES` and the `kind == "archive"` signal
already set at `scan/pipeline.py:186`; add stdlib `zipfile` central-directory
listing (RESEARCH "cheap zip member listing"). `bundles.py` reuses the `is_dir`
handling seen in `scan/walk.py:146-178` and emits one `tree_instances` row.

---

### `disposition/sensitive.py` (service, pure + bounded I/O)

**Analog:** `scan/signals.py` (pure detectors) + `scan/pipeline.py:64-74`
(`_read_header` bounded read). Filename/path/magic signals come from catalog data
already captured in M0 (no re-read, D2-07). The bounded content sniff copies the
`_read_header` bounded-read discipline:
```python
def _read_header(path, n=signals.HEADER_SNIFF_BYTES) -> bytes:
    try:
        with open(path, "rb") as fh: return fh.read(n)
    except OSError:
        return b""
```
Use a `max_sniff_bytes` config knob (D2-07 discretion; RESEARCH recommends 64 KiB).
BIP39 / Monero wordlists ship as embedded data modules (no pip dep). **Security
(V7): never log the matched secret bytes — log rule id + path only.** Graceful
degrade like `signals.ExifBatch` (`scan/signals.py:170-187`): a missing wordlist or
unreadable file never aborts the pass.

---

### `disposition/manifest.py` (utility, terminal UX)

**Analog:** `commands/status.py:142-161` `_render_fleet` — plain aligned-table
rendering with computed column widths, no `rich`/TUI dep (D2-17). The skip-manifest
is a collapsible directory tree (D2-16); reuse the width-alignment idiom and write
the COMPLETE manifest to a plain greppable file per drive (like `events.py`'s
`Path.open("a")` sink discipline at `events.py:103-105`, destination-side only).

---

### `dedup/reports.py` (service, SQL)

**Analog:** `commands/status.py:32-45` `_FLEET_QUERY` — a module-level named SQL
constant read through a read-only WAL connection (`db.connect_readonly`,
`catalog/db.py:40-46`), never blocking the writer. The `dupes` GROUP BY streams off
the already-present covering index `idx_files_hash(hash, drive_id, size)`
(`catalog/schema.sql:90`). Copy the read-only-connection pattern from
`commands/status.py:192-197`:
```python
cfg, rw = open_catalog(config_path); rw.close()
conn = db.connect_readonly(cfg.catalog_path)
```
Verify each view branch with `EXPLAIN QUERY PLAN` showing `USING INDEX` (RESEARCH
Pitfall 5).

---

### `snapshot.py` (service, file-I/O)

**Analog:** `catalog/db.py` (connection factory) + RESEARCH Pattern 5. Net-new but
must run `Connection.backup()` against a dedicated read connection into LOCAL temp,
`PRAGMA integrity_check`, then `shutil.copyfile` + `os.replace` atomic-rename to the
destination (never run backup against the dest FS). Rotation keeps N, never drops
last-good first (NFR-5).

---

### `commands/capture.py` · `ingest.py` · `snapshot.py` (commands)

**Analog:** `commands/scan.py` — the canonical command lifecycle. Copy verbatim:

**Command entry + catalog open** (`commands/scan.py:46-60`):
```python
def run(config_path: str | None, slug: str) -> list[str]:
    cfg, conn = open_catalog(config_path)
    try:
        row = conn.execute(
            "SELECT id, device_id, mount_point, media_kind FROM drives WHERE slug=?",
            (slug,)).fetchone()
        if row is None:
            raise click.ClickException(f"no registered drive with slug '{slug}'.")
```

**Open a lifecycle generation row + audited transition** (`commands/scan.py:111-125`):
```python
scan_id = conn.execute(
    "INSERT INTO scans (drive_id, started_at, status, tool_version) VALUES (?,?,?,?)",
    (drive_id, started, "running", __version__)).lastrowid
events.emit(conn, "scan-open", slug, {"scan_id": scan_id, "resumed": False})
conn.commit()
```
`capture`/`ingest` open the equivalent generation, advance `drives.status`
(`registered→scanned→classified→ingested`, FR-D4) and emit FR-R4 events the same way.

**Single-writer lifecycle** (`commands/scan.py:132-160`) — construct one
`CatalogWriter(conn, ...)`, `writer.start()`, run the pipeline, `writer.close()` in
an inner `finally` BEFORE the outer handler touches `conn`. This discipline is
mandatory; copy it exactly.

**Fail-resumable error handling** (`commands/scan.py:161-200`) — on a mid-run
destination write failure, mark the generation resumable (`interrupted` + finished_at),
emit an audited reason, re-raise as a clean `ClickException` (never a raw sqlite
traceback). Copy this block.

**Derived tallies from committed truth, not in-memory counters**
(`commands/scan.py:216-222`):
```python
bytes_hashed, files_seen, errors = conn.execute(
    "SELECT COALESCE(SUM(size) FILTER (WHERE hash IS NOT NULL), 0), COUNT(*), "
    "COUNT(*) FILTER (WHERE error IS NOT NULL) FROM files WHERE drive_id=? AND scan_id=?",
    (drive_id, scan_id)).fetchone()
```
The M1 staged-keep tally MUST likewise be derived from committed `objects.state`
(single source of truth = the G1 proof), never from an in-memory tee counter —
this is how D2-13 (teed-then-skipped never counted) stays correct after a resume.

`ingest --pending` (FR-I5) is a catalog query over deferred objects — no extra
state, mirror the resume-set query at `commands/scan.py:95-100`.

---

### `commands/preflight_dest.py` (command)

**Analog:** `commands/scan.py` (entry/exit) + `commands/status.py` (report render).
Runs the Platform capability probes (see below), hard-blocks the FATAL set
(EXDEV / no atomic cross-dir rename, FR-I8), warns-and-degrades the rest (D2-20).
Copy the fatal-vs-degrade report render from `_render_drive`
(`commands/status.py:164-189`) and offer `--json` like `status`
(`commands/status.py:208-218`).

---

### `commands/dupes.py` (+`report`) (command)

**Analog:** `commands/status.py` — read-only connection, plain table default,
`--json` opt-in (`commands/status.py:208-218`). Content is SPEC-locked; presentation
is the M0 status ethos (Claude's discretion, D2 deferred). Copy `_render_fleet`
width-alignment (`status.py:142-161`) for the duplicate-factor / novelty tables.

---

### `commands/approve.py` (+`reject`) (command, interactive Gate 1)

**Analog:** `commands/scan.py` (mutation + event) + `commands/status.py`
(`_recent_events` read, `status.py:117-130`). Each approve/reject/defer per directory
node is a status transition + an FR-R4 event (D2-18) — copy the
`events.emit(...) → conn.commit()` idiom (`scan.py:252-264`). Child-overrides-parent
cascade is resolved most-specific-path-wins (the `dir_decisions` design is the
planner's — see RESEARCH Open Question 2).

---

### `catalog/schema.sql` (MODIFY) + `catalog/migrations.py` (MODIFY)

**Analog:** self. **EXTEND, never migrate** (R-OQ2). The M0 `files` table already
carries every M1 column created-NULL (`catalog/schema.sql:82-89`:
`bundle_root`, `tree_instance_id`, `companion_group`, `flags`) and the dedup covering
index (`schema.sql:90`). M1 only CREATEs the deferred §10 tables/views.

**Table-creation style to mirror** (`catalog/schema.sql:16-49`) — `CREATE TABLE IF
NOT EXISTS`, explicit `CHECK` constraints on status enums, `created_at`/`updated_at`
TEXT ISO-8601, `REFERENCES` FKs. New M1 tables: `tree_instances` (+ `incomplete
INTEGER NOT NULL DEFAULT 0`, RESEARCH Pattern 4), `objects`, `classifications`,
`exclusions`, and — per RESEARCH Pitfall 7 — `plans`/`plan_items` created EMPTY so
`v_unaccounted` compiles. Create the SPEC §10 indexes
(`idx_classifications_lookup`, `idx_plan_items_hash`, etc.) in the same migration.

**Migration registration** (`catalog/migrations.py:19-25`):
```python
def _migration_001_baseline(conn): conn.executescript(_SCHEMA_SQL.read_text(...))
_MIGRATIONS: list[tuple[int, object]] = [
    (1, _migration_001_baseline),
]
```
Add `(2, _migration_002_m1_tables)` reading a `schema_m1.sql` sibling. `apply`
(`migrations.py:40-58`) already runs each migration in its own txn and bumps
`user_version` — no change needed to the runner.

---

### `config.py` (MODIFY) + `config/sensitive.yaml` (NEW)

**Analog:** `config.py` `load`/`_overlay` (`config.py:62-97`) — baked defaults +
overlay, deep-merge per section, runs with no file present. `config/sensitive.yaml`
follows the existing `config/junk.yaml` / `config/bundles.yaml` shape (layered
rule families, versioned header comment).

**⚠ Load-bearing gap (OQ-1 resolved by mapping):** `config.py` uses **`tomllib`
only** (`config.py:13, 88-89`) and **no source file references YAML** (`grep -rn -i
yaml src/` → zero hits). `pyproject.toml` lists no YAML parser. The three
`config/*.yaml` seeds exist as data but are **not loaded by any M0 code**. The
planner MUST decide the loader path before disposition can consume the rules:
1. add `PyYAML` (the ONLY new-dependency candidate) behind the legitimacy gate
   (`checkpoint:human-verify` + slopcheck, per RESEARCH), OR
2. convert the seeds to TOML-native (aligns with the M0 `tomllib` + NFR-8
   "config in one TOML" preference — zero new deps).
Either way, extend `config.py` with a rule-pack loader mirroring the `_overlay`
merge, and record the loaded config version in the catalog (versioned-config-in-
catalog convention noted in CONTEXT §"Established Patterns").

---

### `platform/base.py` (MODIFY) + `platform/macos.py` (MODIFY)

**Analog:** self — the `Platform` ABC and `MacOSPlatform` adapter (DD-11: the ONLY
place OS-specifics live). Add new `@abstractmethod`s for the destination-capability
probes and TM detection; give them **graceful-degrade default implementations** on
the base so skeletal Linux/Windows adapters keep importing — exactly the pattern
already used for `inhibit_sleep` and `resolve_device_node`.

**Default-degrade method pattern to copy** (`platform/base.py:82-110`):
```python
def inhibit_sleep(self) -> contextlib.AbstractContextManager[None]:
    return contextlib.nullcontext()          # no-op default; macOS overrides
def resolve_device_node(self, mount: str) -> str | None:
    return mount                             # pass-through default; macOS overrides
```
New probes (FR-I7): `probe_cross_dir_rename` (the ONE fatal EXDEV check — see
RESEARCH "EXDEV probe"), free-space report, birthtime settability, case-sensitivity,
mtime granularity, path-length floor. Base returns a conservative/degrade verdict;
`MacOSPlatform` implements the real probe.

**macOS subprocess idiom to copy** (`platform/macos.py:104-154`) — the
`subprocess.run([...], capture_output=True, timeout=..., check=True)` +
`plistlib.loads` pattern for `diskutil`, with strict output validation (regex guard
`_DEV_NODE_RE`, `macos.py:41`) and a `return None`/degrade on any
`(OSError, subprocess.SubprocessError, ValueError)`. TM detection: HFS+ uses the
`(st_dev, st_ino)` seen-set already proven in `scan/walk.py:89-91, 227-235`; APFS TM
uses `diskutil apfs listSnapshots` + `mount_apfs -s` (root+FDA). NEVER
`mount_apfs -o noowners` (TCC-bypass, CVE-2020-9771).

**birthtime SET** builds on the existing `read_birthtime` (`macos.py:206-214`).

---

### `cli.py` (MODIFY) + `commands/__init__.py` (REUSE)

**Analog:** `cli.py:50-107` — the `@main.command()` + `@click.argument` +
`@click.pass_context` + lazy `from .commands import X as impl` verb-registration
pattern. Register `capture`, `ingest`, `preflight-dest`, `dupes`, `report`,
`approve`, `reject`, `snapshot` identically. The `--json` flag idiom is at
`cli.py:93-101`. `commands/__init__.py:21-36` (`open_catalog`, `resolve_platform`)
is reused unchanged by every new command.

---

### Tests (`tests/unit/`, `tests/integration/`, `tests/chaos/`)

**Analog:** the existing M0 test layout (`tests/unit`, `tests/integration`,
`tests/chaos` already present). RESEARCH §"Phase Requirements → Test Map" enumerates
every target file. Pure disposition modules (`rules`/`junk`/`bundles`/`containers`/
`sensitive`) mirror the signals unit-test style (no OS/DB, injected fixtures);
CAS/snapshot get chaos (`kill -9`) tests; dedup/multivolume get benchmark-marked
integration tests. `hash_fn` injection (`scan/pipeline.py:136`) is the established
fault-injection seam — `capture` must preserve it.

---

## Shared Patterns

### Single-writer discipline
**Source:** `catalog/writer.py:31-149` (`CatalogWriter`) + `catalog/db.py:24-37`.
**Apply to:** `scan/capture.py`, `cas/*`, every `commands/*` mutation.
All N producers funnel `(sql, rows)` batches through ONE `CatalogWriter`; the write
connection is passed in, never created in the producer. `submit` applies bounded
backpressure but raises promptly if the writer died (`writer.py:56-76`) — copy this
liveness contract into the CAS tee pool. NEVER open a second write connection
(RESEARCH anti-pattern; `SQLITE_BUSY` storm).

### Parameterized SQL only (ASVS V5)
**Source:** `scan/pipeline.py:44-61` (`FILE_UPSERT_SQL`), used at `pipeline.py:219`.
**Apply to:** every SQL statement in this phase.
Never string-interpolate paths/hashes/EXIF/config into SQL. Extend the existing
upsert with M1 columns rather than writing a parallel insert.

### Dual-write audit events (FR-R2/FR-R4)
**Source:** `events.py:58-79` (`emit`) — inserts the `events` row AND appends the
JSONL line inside the caller's open transaction, before commit.
**Apply to:** every lifecycle transition — disposition verdicts, Gate-1
approve/reject/defer, CAS stage/cleanup, `drives.status` advances, snapshots.
```python
events.emit(conn, kind, subject, detail)   # dual-write, does NOT commit
conn.commit()                               # caller commits → atomic with the mutation
```
Timestamps via `events.utc_now()` (`events.py:39-41`, ISO-8601 UTC).

### Keep-dominance composition (D2-01/D2-02, FR-C9)
**Source:** RESEARCH Pattern 1 (SQL) + the object grouping enabled by
`idx_files_hash(hash, drive_id, size)` (`catalog/schema.sql:90`).
**Apply to:** `dedup/reports.py`, disposition object-verdict query.
Directory decisions compose up to object verdicts by keep-dominance; sensitive
(`objects.sensitive=1`) and TM members (`tree_instances.kind='backup:time-machine'`)
are absolute keep overrides. Pure SQL over the existing covering index.

### Terminal-first rendering + `--json` (M0 UX ethos, D2-17)
**Source:** `commands/status.py:142-161` (`_render_fleet`), `status.py:208-218`
(`--json`), `db.connect_readonly` for report reads (`db.py:40-46`).
**Apply to:** `dupes`/`report`, `preflight-dest`, the skip-manifest render.
Plain aligned tables, computed widths, no `rich`/TUI; reports read through a
read-only WAL connection that never blocks the writer.

### Graceful platform degrade (DD-11)
**Source:** `platform/base.py:82-110` (default no-op / pass-through methods),
`scan/signals.py:170-187` (`ExifBatch.available` degrade).
**Apply to:** new Platform probes, sensitive wordlist/sniff, APFS TM enumeration.
A missing capability/binary/tool returns a degrade verdict — NEVER a healthy/false
positive, and NEVER aborts the run.

### Single-touch source read (G2) + no source write (NFR-1/DD-5)
**Source:** `scan/pipeline.py:64-74` (`_read_header` bounded, same pass),
`scan/pipeline.py:1-25` (docstring: no source path opened for writing).
**Apply to:** `capture` tee, sensitive sniff. Hash + signals + sniff + tee all come
from ONE source read; only the destination CAS is written.

---

## No Analog Found

| File | Role | Data Flow | Reason / Guidance |
|------|------|-----------|-------------------|
| `cas/store.py` | service | file-I/O | No M0 CAS exists. Build from RESEARCH Pattern 2 (SPEC §10.3), reusing M0 fsync/atomic-rename/`blake3` primitives. Mechanism is net-new; conventions are borrowed. |
| `cas/tee.py` | service | streaming | No M0 tee stage. Backpressure shape borrowed from `catalog/writer.py`; the tee-during-hash coupling is new (RESEARCH §11.2.4). |
| `snapshot.py` | service | file-I/O | No M0 live-WAL snapshot. Build from RESEARCH Pattern 5 (`Connection.backup()`); `catalog/db.py` supplies the connection idiom only. |

*(All three are "no direct analog" for mechanism only — each still inherits the
shared single-writer / dual-write / atomic-rename conventions above.)*

---

## Metadata

**Analog search scope:** `src/diskarchiver/` (all 24 `.py` + `catalog/schema.sql`),
`config/`, `pyproject.toml`, `tests/` layout.
**Files scanned:** 26 source/config files read in full (all ≤281 lines; single-pass
reads, no re-reads).
**Key cross-cutting finding (OQ-1):** M0 has NO YAML parser and NO code loads the
`config/*.yaml` seeds — this is a hard prerequisite the planner must resolve
(gated `PyYAML` vs TOML-native) before disposition can consume rules.
**Pattern extraction date:** 2026-07-07

---

## PATTERN MAPPING COMPLETE

**Phase:** 2 - Disposition, Ingest & Dedup (M1)
**Files classified:** 30
**Analogs found:** 27 / 30

### Coverage
- Files with exact analog: 13
- Files with role-match / partial analog: 14
- Files with no analog (net-new mechanism): 3 (`cas/store.py`, `cas/tee.py`, `snapshot.py`)

### Key Patterns Identified
- All catalog writes funnel through the ONE `CatalogWriter` thread (`catalog/writer.py`); `capture` is a NEW sibling pipeline to `scan_drive`, never a `scan` modification (D2-11).
- Every lifecycle transition is a parameterized-SQL mutation + `events.emit` dual-write inside the same transaction, then `conn.commit()` (`events.py` + `commands/scan.py`).
- Terminal-first tables + `--json` over a read-only WAL connection (`commands/status.py`); Platform capabilities degrade gracefully via base-class defaults (`platform/base.py`).
- Schema is EXTENDED not migrated (R-OQ2): M1 `files` columns + dedup index already exist; migration 002 only CREATEs the deferred §10 tables/views (incl. empty `plans`/`plan_items` so `v_unaccounted` compiles).
- **Blocker surfaced:** no YAML parser in M0 and no code loads the config seeds (OQ-1) — planner must gate `PyYAML` or go TOML-native before disposition rules can load.

### File Created
`/Users/gareth/git/diskarchiver/.planning/phases/02-disposition-ingest-dedup-m1/02-PATTERNS.md`

### Ready for Planning
Pattern mapping complete. The planner can reference each analog file + line range directly in PLAN.md action sections.
