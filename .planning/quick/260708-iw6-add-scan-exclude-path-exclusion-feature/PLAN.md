---
task: quick/260708-iw6-add-scan-exclude-path-exclusion-feature
type: execute
autonomous: true
files_modified:
  - src/diskarchiver/catalog/schema_scan_exclude.sql
  - src/diskarchiver/catalog/migrations.py
  - src/diskarchiver/scan/exclude.py
  - src/diskarchiver/scan/pipeline.py
  - src/diskarchiver/config.py
  - src/diskarchiver/cli.py
  - src/diskarchiver/commands/scan.py
  - src/diskarchiver/commands/status.py
  - tests/unit/test_exclude.py
  - tests/integration/test_scan_exclude.py
requirements:
  - "R1: repeatable --exclude on scan + [scan].exclude config (CLI extends config)"
  - "R2: volume-relative matching, subtree/prefix + filename-glob forms"
  - "R3: G1 — excluded files enumerated + recorded (hash NULL, reason set), never read/hashed; count as done for resume"
  - "R4: excluded count surfaced in scan progress + status <slug>"
  - "R5: read-only, follows byte-lex walk / single CatalogWriter / resumable patterns"
  - "R6: unit test for matcher (prefix + glob edge cases) + integration test proving no-hash + completeness balance"

must_haves:
  truths:
    - "diskarchiver scan adata --exclude '.bitcoin' --exclude '*.dmg' runs and records .bitcoin/** and *.dmg files as excluded, unhashed rows while hashing the rest"
    - "An excluded regular file gets a files row with hash NULL and excluded_reason set; its bytes are never opened/read"
    - "[scan].exclude config patterns apply and CLI --exclude patterns EXTEND (not replace) them"
    - "excluded rows are treated as done by the resume skip_paths mechanism"
    - "excluded count appears in scan output and in status <slug>"
    - "hashed + errors + excluded + resume-skipped == enumerated (files_seen)"
  artifacts:
    - path: "src/diskarchiver/scan/exclude.py"
      provides: "ExcludeMatcher: volume-relative subtree/prefix + filename-glob matcher returning the exclusion reason"
    - path: "src/diskarchiver/catalog/schema_scan_exclude.sql"
      provides: "forward-only ALTER adding files.excluded_reason"
    - path: "tests/unit/test_exclude.py"
      provides: "matcher unit coverage incl. partial-name false-match, case, nesting"
    - path: "tests/integration/test_scan_exclude.py"
      provides: "end-to-end acceptance: excluded-not-hashed + completeness balance + status count"
  key_links:
    - from: "src/diskarchiver/commands/scan.py"
      to: "src/diskarchiver/scan/pipeline.py:scan_drive(exclude=...)"
      via: "matcher built from config[scan].exclude + CLI patterns, passed into the pipeline"
      pattern: "exclude="
    - from: "src/diskarchiver/scan/pipeline.py"
      to: "files.excluded_reason"
      via: "FILE_UPSERT_SQL writes excluded_reason for matched paths without opening the file"
      pattern: "excluded_reason"
---

<objective>
Add scan-time path exclusion to the `scan` verb: a repeatable `--exclude PATTERN`
CLI option plus a `[scan] exclude = [...]` config list (CLI EXTENDS config) that
lets large/irrelevant subtrees be skipped from BYTE reading/hashing — WITHOUT
violating core value G1 (completeness with proof). Every path on the drive stays
accounted for: an excluded regular file is still enumerated and gets a durable
`files` row marked as an explicit, reason-tagged exclusion (`user-requested` for
CLI, `config` for config-sourced), it is just never opened or hashed.

Purpose: retiring a drive requires a machine-checkable proof that every file is
hash-verified OR explicitly excluded (G1). Exclusion must be a first-class,
audited disposition — never a silent drop.

Output: an `ExcludeMatcher` module, a forward-only schema column
`files.excluded_reason`, pipeline + CLI + config + status wiring, and unit +
integration tests. Acceptance command:
`diskarchiver scan adata --exclude '.bitcoin' --exclude '*.dmg'`.
</objective>

<execution_context>
@$HOME/.claude/get-shit-done/workflows/execute-plan.md
</execution_context>

<context>
@CLAUDE.md

Key facts established by reading the real code (do NOT re-derive):

- **`files` schema** (`src/diskarchiver/catalog/schema.sql`): columns include
  `hash BLOB` (NULL while in-flight or on error), `error TEXT` (errno/message,
  FR-S4), `flags INTEGER` (bitfield), and the M1 grab-bags. There is NO column
  today that cleanly carries an exclusion reason.
- **Migrations** (`src/diskarchiver/catalog/migrations.py`): forward-only, keyed
  on `PRAGMA user_version`. Each migration is a `(target_version, callable)` in
  `_MIGRATIONS`; the callable `executescript`s a sibling `.sql` file (see
  `schema_m1.sql`, `schema_dir_decisions.sql`). `SCHEMA_VERSION` is derived as
  `max(...)`. The `files` table already exists by migration 1, so a new column is
  added via `ALTER TABLE ... ADD COLUMN` in a NEW migration — the baseline
  `schema.sql` is FROZEN and must not be edited.
- **Walk** (`src/diskarchiver/scan/walk.py`): yields one `WalkEntry` per file /
  symlink / error, with `entry.path` = NFC, `/`-separated, volume-relative path
  (relative to `mount_point`). Directories are recursed (still enumerating their
  files) — exclusion must NOT prune recursion, or child files would go
  unaccounted (a G1 hole).
- **Pipeline** (`src/diskarchiver/scan/pipeline.py`): `scan_drive(...)` calls
  `_handle(entry)` per entry. The resume fast-path is
  `if entry.is_regular and entry.path in skip: files_skipped += 1; return`. The
  hash/read happens ONLY for `entry.is_regular` with no walk-error. `FILE_UPSERT_SQL`
  is the sole write path; rows go through the single `CatalogWriter`. `ScanStats`
  holds the rolling counters; `_emit_summary` prints progress.
- **Resume** (`src/diskarchiver/commands/scan.py`): `skip_paths` is built from
  `SELECT path FROM files WHERE drive_id=? AND scan_id=? AND (hash IS NOT NULL OR error IS NOT NULL)`.
  Terminal tallies (`files_seen`, `bytes_hashed`, `errors`) are derived from
  COMMITTED `files` truth, never in-memory counters (WR-02). The summary line is
  the last `return [...]`.
- **Config** (`src/diskarchiver/config.py`): TOML overlaid on baked defaults via
  `_overlay`; add a new `[scan]` table exactly like `[llm]`/`[classify]`/`[vision]`
  (a `dict` field on `Config`, guarded `isinstance(..., dict)` load).
- **CLI** (`src/diskarchiver/cli.py`): `scan` is `@click.argument("slug")` →
  `impl.run(config_path, slug)`. Add a `multiple=True` `--exclude` option.
- **Status** (`src/diskarchiver/commands/status.py`): `_FLEET_QUERY` aggregates
  per-drive counts from `files`; `_last_scan` / `_render_drive` render the
  per-drive view. Excluded count is derivable directly from `files`.

## Schema decision (LOCKED)

Add ONE new column `files.excluded_reason TEXT` via a new forward-only migration
(migration 4). Rationale:
- `error` is unsuitable: `status` counts `error IS NOT NULL` as read-errors and
  resume treats it as "done" — putting an exclusion there would mis-report an
  exclusion as a read-error (violates R4) and conflate two distinct dispositions.
- `flags` (bitfield) is unsuitable alone: it cannot carry the required reason
  string (`user-requested` vs `config`).
- `excluded_reason IS NOT NULL` is BOTH the queryable "is excluded" predicate AND
  the reason store — one minimal column satisfies R3 + R4 with a single source of
  truth, and the row partitions cleanly (each regular-file row has exactly one of:
  `hash` set / `error` set / `excluded_reason` set), which is what makes the R6
  completeness balance machine-checkable.
- Mechanism: new sibling `schema_scan_exclude.sql` (`ALTER TABLE files ADD COLUMN
  excluded_reason TEXT;`) registered as `_migration_004_scan_exclude` in
  `_MIGRATIONS`. Do NOT edit `schema.sql` (a fresh DB would then double-add the
  column via mig 1 + mig 4). Existing catalogs get the column via the ALTER; fresh
  catalogs get it because all migrations run in order.

## Matching semantics (LOCKED, document in `exclude.py` docstring)

Patterns match against the NFC volume-relative `entry.path`:
- A pattern with NO glob metacharacter (`* ? [`) → SUBTREE / PREFIX match:
  matches iff `path == pattern` OR `path.startswith(pattern + "/")`. So `.bitcoin`
  matches `.bitcoin` and `.bitcoin/wallet.dat`, but NOT `.bitcoinX` (no false
  partial-name match).
- A pattern WITH a glob metacharacter → FILENAME GLOB: `fnmatch.fnmatchcase` of the
  path's basename (final `/`-segment). So `*.dmg` matches `foo/bar.dmg`.
- Matching is CASE-SENSITIVE (`fnmatchcase` + exact prefix) for determinism over
  recorded paths, independent of the host FS case-folding.
</context>

<tasks>

<task type="auto" tdd="true">
  <name>Task 1: Add files.excluded_reason migration + ExcludeMatcher module + matcher unit tests</name>
  <files>src/diskarchiver/catalog/schema_scan_exclude.sql, src/diskarchiver/catalog/migrations.py, src/diskarchiver/scan/exclude.py, tests/unit/test_exclude.py</files>
  <behavior>
    - `.bitcoin` (no metachar) matches `.bitcoin` and `.bitcoin/wallet.dat`; does NOT match `.bitcoinX` or `.bitcoinX/y` (partial-name false match guarded).
    - `*.dmg` matches `x.dmg` and `a/b/c.dmg`; does NOT match `x.dmgx` or `notes.txt`.
    - Case-sensitive: `*.DMG` does NOT match `x.dmg`.
    - Nested subtree: `a/b` matches `a/b` and `a/b/c/d.txt`, not `a/bc`.
    - Reason plumbing: a matcher built from config patterns (reason `config`) and
      CLI patterns (reason `user-requested`) returns the correct reason string;
      when a path matches both sources, CLI (`user-requested`) wins (CLI extends
      and takes precedence).
    - Empty matcher (no patterns) returns None for every path.
  </behavior>
  <action>Create `src/diskarchiver/catalog/schema_scan_exclude.sql` containing exactly `ALTER TABLE files ADD COLUMN excluded_reason TEXT;` (with an explanatory header comment referencing the schema decision above and G1). In `migrations.py` add `_SCHEMA_SCAN_EXCLUDE_SQL = Path(__file__).with_name("schema_scan_exclude.sql")`, a `_migration_004_scan_exclude(conn)` that `executescript`s it, and append `(4, _migration_004_scan_exclude)` to `_MIGRATIONS`. Do NOT modify `schema.sql`. Create `src/diskarchiver/scan/exclude.py` exposing an immutable `ExcludeMatcher` built via a `compile_excludes(cli_patterns, config_patterns)` (or equivalent) factory that stores `(pattern, reason)` pairs with CLI patterns ordered so they take precedence, and a `match(path: str) -> str | None` returning the reason of the first matching pattern. Implement the two match forms per the LOCKED semantics: metachar detection via `any(c in pattern for c in "*?[")`, prefix form via `path == pattern or path.startswith(pattern + "/")`, glob form via `fnmatch.fnmatchcase(path.rsplit("/", 1)[-1], pattern)`. Document the semantics in the module docstring. Reason constants: `user-requested` and `config`. Write `tests/unit/test_exclude.py` covering every case in `<behavior>`.</action>
  <verify>
    <automated>cd /Users/gareth/git/diskarchiver && uv run pytest tests/unit/test_exclude.py -q && uv run python -c "import sqlite3, tempfile, os; from diskarchiver.catalog import db, migrations; p=tempfile.mktemp(suffix='.sqlite'); c=db.connect(p); migrations.apply(c); cols=[r[1] for r in c.execute('PRAGMA table_info(files)')]; assert 'excluded_reason' in cols, cols; print('excluded_reason present; version', c.execute('PRAGMA user_version').fetchone()[0])"</automated>
  </verify>
  <done>Migration 4 adds `files.excluded_reason` on a fresh catalog (present in PRAGMA table_info, user_version==4); `ExcludeMatcher` returns correct reasons for all `<behavior>` cases; `tests/unit/test_exclude.py` passes.</done>
</task>

<task type="auto" tdd="true">
  <name>Task 2: Wire ExcludeMatcher into scan_drive — record excluded rows without reading, count them</name>
  <files>src/diskarchiver/scan/pipeline.py</files>
  <behavior>
    - `scan_drive(..., exclude=matcher)`: for a regular file whose `entry.path`
      matches, a files row is written with `hash IS NULL` and
      `excluded_reason` = the matcher's reason, and the injected `hash_fn` is
      NEVER called for that path (no byte read).
    - Non-matching regular files are hashed exactly as before.
    - Excluded files are NOT sniffed for MIME/kind/exif and do not create an
      exiftool process.
    - Walk-error entries (`entry.error` set) stay error rows — exclusion never
      converts an error into an exclusion.
    - Resume: a path already in `skip_paths` is still skipped first (exclusion
      check runs only for not-yet-done regular files).
    - `ScanStats.excluded` counts excluded files; `_emit_summary` includes it.
  </behavior>
  <action>Add `excluded: int = 0` to `ScanStats`. Add an `exclude=None` keyword parameter to `scan_drive` (an `ExcludeMatcher` or None; document it). Extend `FILE_UPSERT_SQL`: add `excluded_reason` to the INSERT column list, its `?` placeholder, and an `excluded_reason=excluded.excluded_reason` line in the `ON CONFLICT ... DO UPDATE SET`. In `_handle`, after the existing `skip_paths` fast-path and for the `entry.is_regular and entry.error is None` branch ONLY, compute `reason = exclude.match(entry.path) if exclude is not None else None` BEFORE the hash block; when `reason is not None`, set `stats.excluded += 1`, leave `digest`/`mime`/`kind`/`exif_json` as None, skip the read+hash+sniff entirely, and fall through to the row submit carrying `excluded_reason=reason`. Add `excluded_reason` (None by default) to the row tuple in the correct positional slot matching the new SQL. Update `_emit_summary` to include `stats.excluded` (e.g. append `, {excluded} excluded`). Keep the health-monitor + halt logic untouched; an excluded file feeds no read-latency sample (there is no read). No source path is ever opened for an excluded file (NFR-1 / R5).</action>
  <verify>
    <automated>cd /Users/gareth/git/diskarchiver && uv run pytest tests/unit/test_scan.py -q</automated>
  </verify>
  <done>`scan_drive` accepts `exclude=`, writes excluded rows (hash NULL + excluded_reason) without invoking `hash_fn` for matched paths, counts them in `ScanStats.excluded`, and the existing scan unit tests still pass.</done>
</task>

<task type="auto">
  <name>Task 3: CLI --exclude + [scan] config + resume/summary/status reporting</name>
  <files>src/diskarchiver/config.py, src/diskarchiver/cli.py, src/diskarchiver/commands/scan.py, src/diskarchiver/commands/status.py</files>
  <action>Config: add `scan: dict[str, Any] = field(default_factory=dict)` to the `Config` dataclass (docstring: the `[scan]` table, e.g. `exclude = [...]`), and in `load()` add `if isinstance(data.get("scan"), dict): cfg.scan = _overlay(cfg.scan, data["scan"])` alongside the existing table loads. CLI: on the `scan` command add `@click.option("--exclude", "exclude", multiple=True, help="Exclude PATTERN from byte-reading/hashing (repeatable); still enumerated + recorded as an explicit exclusion (G1). Subtree/prefix (e.g. '.bitcoin') or filename glob (e.g. '*.dmg'). Extends [scan].exclude in config.")` and pass `exclude` into `impl.run(...)`. commands/scan.py `run(config_path, slug, exclude=())`: read `config_patterns = list(cfg.scan.get("exclude", []))`, build the matcher via `exclude_mod.compile_excludes(cli_patterns=list(exclude), config_patterns=config_patterns)` (or None when both empty), and pass it as `exclude=` to `pipeline.scan_drive(...)`. Extend the resume `skip_paths` query predicate to `(hash IS NOT NULL OR error IS NOT NULL OR excluded_reason IS NOT NULL)` so excluded rows count as done. Extend the terminal committed-truth tally query to also compute `excluded = COUNT(*) FILTER (WHERE excluded_reason IS NOT NULL)` and append the excluded count to the returned summary line (e.g. `..., {excluded} excluded`). commands/status.py: add `COUNT(f.id) FILTER (WHERE f.excluded_reason IS NOT NULL) AS excluded` to `_FLEET_QUERY`, carry it in the `_fleet` dict, and surface it in `_render_drive` (add an `Excluded: {excluded}` line) and in the per-drive JSON view; the fleet table headers may stay unchanged (per-drive is the R4 requirement) — expose `excluded` in the per-drive dict/JSON. Keep all reads read-only (T-07-03).</action>
  <verify>
    <automated>cd /Users/gareth/git/diskarchiver && uv run ruff check src/diskarchiver && uv run python -c "from click.testing import CliRunner; from diskarchiver.cli import main; r=CliRunner().invoke(main, ['scan','--help']); assert '--exclude' in r.output, r.output; print('--exclude wired')"</automated>
  </verify>
  <done>`scan --help` shows `--exclude`; `[scan].exclude` config loads and CLI patterns extend it; resume `skip_paths` includes excluded rows; the scan summary line and `status <slug>` both report an excluded count; ruff is clean.</done>
</task>

<task type="auto">
  <name>Task 4: End-to-end acceptance integration test</name>
  <files>tests/integration/test_scan_exclude.py</files>
  <action>Following the `tests/integration/test_resume_error_tally.py` pattern (CliRunner + `_install_fake_platform(monkeypatch, fake_platform)` monkeypatching `diskarchiver.platform.get_platform`, a `--config` TOML with a `catalog_path`, and read-only sqlite queries), build a source tree containing: several normal files (e.g. `keep_0.txt`..`keep_2.txt`), a `.bitcoin/` subdirectory with `wallet.dat` + a nested file, a top-level `installer.dmg`, and a decoy `.bitcoinX/note.txt` that must NOT be excluded. Put one exclude in `[scan] exclude = ['.bitcoin']` in the config TOML and pass `--exclude '*.dmg'` on the CLI (proving CLI EXTENDS config). Run `register` → `attach` → `scan <slug> --exclude '*.dmg'`. Assert from the committed catalog (read-only connection): (a) every file under `.bitcoin/` has `hash IS NULL` and `excluded_reason='config'`; (b) `installer.dmg` has `hash IS NULL` and `excluded_reason='user-requested'`; (c) `.bitcoinX/note.txt` and all `keep_*.txt` are hashed (`hash IS NOT NULL`, `excluded_reason IS NULL`); (d) the completeness balance holds: `COUNT(hash NOT NULL) + COUNT(error NOT NULL) + COUNT(excluded_reason NOT NULL) == COUNT(*)` over the generation. Additionally prove no byte read for excluded files by injecting/spying — OR assert it structurally via the hash-NULL invariant plus an `--exclude`-only re-run that skips them; if a hash spy is impractical at the command layer, add a direct `scan_drive` call with a counting `hash_fn` asserting it is never invoked for excluded paths. Finally invoke `status <slug> --json` and assert the parsed `excluded` count equals the number of excluded rows.</action>
  <verify>
    <automated>cd /Users/gareth/git/diskarchiver && uv run pytest tests/integration/test_scan_exclude.py -q</automated>
  </verify>
  <done>The integration test passes, proving the acceptance command records `.bitcoin/**` (reason `config`) and `*.dmg` (reason `user-requested`) as unhashed exclusions, hashes everything else (including the `.bitcoinX` decoy), the completeness balance holds, and `status <slug>` reports the excluded count.</done>
</task>

</tasks>

<verification>
- `uv run pytest tests/unit/test_exclude.py tests/unit/test_scan.py tests/integration/test_scan_exclude.py -q` — all pass.
- `uv run ruff check src/diskarchiver` — clean.
- Fresh catalog reaches `user_version == 4` with `files.excluded_reason` present.
- Acceptance: `diskarchiver scan <slug> --exclude '.bitcoin' --exclude '*.dmg'` runs, records the excluded subtree/glob as unhashed reason-tagged rows, hashes the rest, and the G1 balance (hashed + errors + excluded + resume-skipped == enumerated) holds.
</verification>

<success_criteria>
- `--exclude` is a repeatable `scan` option; `[scan].exclude` config is honored; CLI extends (not replaces) config.
- Excluded regular files are enumerated and recorded (`hash IS NULL`, `excluded_reason` in {`user-requested`,`config`}) and are never opened/read/hashed.
- Excluded rows count as done for resume `skip_paths`.
- Excluded count is surfaced in scan output and `status <slug>`.
- No source drive is written; existing byte-lex walk / single-writer / resume behavior is preserved.
- Unit + integration tests cover matcher edge cases and the no-hash + completeness-balance guarantees.
</success_criteria>

<output>
This is a quick task — no SUMMARY file is required unless the executor prefers one. Land each task as its own atomic commit.
</output>
