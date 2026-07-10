# Coding Conventions

**Analysis Date:** 2026-07-10

## Naming Patterns

**Files:**
- Snake_case module names, one concern per module: `src/diskarchiver/selection/rules.py`, `src/diskarchiver/scan/pipeline.py`, `src/diskarchiver/cas/store.py`.
- CLI subcommand implementations live in `src/diskarchiver/commands/<verb>.py` (e.g. `src/diskarchiver/commands/scan.py`, `src/diskarchiver/commands/preflight_dest.py`) and are imported lazily from `src/diskarchiver/cli.py` inside each command function body (`from .commands import scan as impl`), not at module top — keeps `cli.py` import-light and each verb's heavier deps out of `--help`/startup.
- Test files mirror the module under test with a `test_` prefix and the *concept* name, not always the exact module name: `tests/unit/test_selection.py` covers `src/diskarchiver/selection/rules.py`; `tests/unit/test_catalog.py` covers `src/diskarchiver/catalog/db.py` + `migrations.py` + `writer.py` together.
- As of 2026-07-09 the module formerly named `disposition/` was renamed to `selection/` throughout — use `diskarchiver.selection`, `tests/unit/test_selection.py`; do not reintroduce `disposition` as a module/package name (it remains only as the `stage='disposition'` string literal in catalog rows, e.g. `src/diskarchiver/selection/rules.py:226`).

**Functions:**
- snake_case, verb-first for actions (`classify_directory`, `compose_object_selections`, `smart_blocks_scan`), noun-first for pure predicates/getters (`reason_precedence`, `jsonl_path`).
- Private module-internal helpers prefixed with a single underscore: `_echo`, `_parent_and_name`, `_resolve_backup`, `_backup_qualifying_roots` (`src/diskarchiver/selection/rules.py`, `src/diskarchiver/cli.py`).
- `run(config_path, ...) -> list[str]` is the fixed entry-point signature for every `commands/*.py` module — it opens its own catalog/config, does the work, returns the lines to echo, and closes the connection in a `finally` (see `src/diskarchiver/commands/scan.py:47`). New commands should follow this exact shape so `cli.py` stays a thin dispatcher.

**Variables:**
- Short, local, meaningful: `conn`, `writer`, `cfg`, `drive_id`, `scan_id`. SQL column-order tuples destructured directly from `fetchone()`/loop unpacking (`drive_id, device_id, mount_point, media_kind = row`).
- Module-level constants are `UPPER_SNAKE` with a leading underscore when private: `_DEFAULT_HEALTH_PROFILES`, `_DEFAULT_PIPELINE`, `_MIB`, `_REASON_ORDER` (`src/diskarchiver/config.py`, `src/diskarchiver/selection/rules.py`). Public constants (importable API) have no underscore: `KEEP`, `SKIP_REASONS`, `DEFAULT_ACTOR`, `JSONL_SUFFIX`.
- SQL strings that are reused/tested are named `_UPSERT_SQL` / `*_SQL` module constants rather than inlined string literals, e.g. `_CLASSIFICATION_UPSERT_SQL`, `_SELECTION_DELETE_SQL`, `KEEP_DOMINANCE_SQL` in `src/diskarchiver/selection/rules.py:195-233`.

**Types:**
- `@dataclass(frozen=True)` for small immutable value objects returned from pure functions: `DirVerdict`, `SightingVerdict` (`src/diskarchiver/selection/rules.py:71-86`).
- Mutable config/result objects use plain `@dataclass` with `field(default_factory=...)` for mutable defaults (`Config` in `src/diskarchiver/config.py:58`).
- Duck-typed fakes (`types.SimpleNamespace`) stand in for real adapters in tests instead of formal Protocol/ABC mocks — see `fake_platform` in `tests/conftest.py:66`.
- Custom exceptions subclass the narrowest sensible builtin and are named `<Noun>Error`/`<Noun>Refused`/`<Noun>Exceeded`, always with a docstring explaining *why* it exists (not just what it is): `RulePackError(Exception)` (`src/diskarchiver/config.py:104`), `CatalogTooNewError(RuntimeError)` (`src/diskarchiver/catalog/migrations.py:55`), `IntegrityError(Exception)` (`src/diskarchiver/cas/store.py:44`), `CleanupRefused(Exception)` (`src/diskarchiver/cas/cleanup.py:58`), `SensitiveInManifestError(RuntimeError)` (`src/diskarchiver/selection/manifest.py:34`), `CapExceeded(Exception)` (`src/diskarchiver/llm/estimate.py:73`), `SchemaError(Exception)` (`src/diskarchiver/llm/validate.py:17`), `LLMConfigError(Exception)` (`src/diskarchiver/llm/__init__.py:45`), `SnapshotError(Exception)` (`src/diskarchiver/snapshot.py:62`), `LocalHostError(ValueError)` (`src/diskarchiver/llm/adapters/ollama_native.py:53` and `openai_compat.py:54`).

## Code Style

**Formatting:**
- No `black`/formatter config file present (no `.prettierrc`/formatter section beyond ruff). `ruff` is the sole style tool.
- `pyproject.toml` `[tool.ruff]`: `line-length = 100`, `target-version = "py313"`.
- `[tool.ruff.lint]` `select = ["E", "F", "I", "UP", "B"]` — pycodestyle errors, pyflakes, isort, pyupgrade, and bugbear. No `D` (pydocstyle) or `ANN` (annotations) rules enabled, but the codebase self-imposes both conventions anyway (see below).
- `ruff check src tests` passes clean as of 2026-07-10 (`All checks passed!`) — keep it that way; run `ruff check` before considering a change done.

**Linting:**
- Every module opens with `from __future__ import annotations` (PEP 563 deferred evaluation), enabling `str | None` / `dict[str, Any]` union syntax throughout on Python 3.13 without runtime cost. This is universal — new modules must include it as the first import.
- Bugbear (`B`) is enabled, so mutable default arguments and other footguns are caught at lint time — this is why `Config` fields use `field(default_factory=lambda: copy.deepcopy(...))` rather than a bare mutable default (`src/diskarchiver/config.py:67-90`).

## Import Organization

**Order (enforced by ruff `I`/isort):**
1. `from __future__ import annotations` (always first, own line/group)
2. stdlib (`sqlite3`, `json`, `contextlib`, `pathlib.Path`, `dataclasses`)
3. third-party (`click`, `blake3`)
4. first-party `diskarchiver.*` absolute imports

**Path Aliases:**
- None — no `sys.path` tricks or package aliases. Internal imports are always absolute from the `diskarchiver` package root (`from diskarchiver.catalog.writer import CatalogWriter`, `from diskarchiver import events`) in library code, or explicit relative imports (`from . import __version__`, `from .commands import scan as impl`) inside `src/diskarchiver/cli.py` and `src/diskarchiver/commands/*.py` referring to sibling package members.
- Command modules (`src/diskarchiver/commands/*.py`) import heavier submodules (`scan.pipeline`, `catalog.writer`) at module top since they're already inside the lazy-loaded command; only `cli.py` defers the `commands.*` import itself.

## Error Handling

**Patterns:**
- CLI-facing errors are surfaced as `click.ClickException(msg)` with a human-actionable message that references the relevant FR/spec tag, never a raw traceback — e.g. `src/diskarchiver/commands/scan.py:55` (`no registered drive with slug ...`), `:58` (missing attach binding), `:67` (SMART prefail block), `cli.py:164` (unconfigured destination).
- Internal/library errors that are genuine invariant violations raise domain-specific exceptions (see the `<Noun>Error` list above) with a docstring explaining the failure-closed rationale, not bare `Exception`/`ValueError` unless the vocabulary is intentionally generic (`rules.skip()` raises plain `ValueError` for an unknown reason — `src/diskarchiver/selection/rules.py:48-56`).
- **Fail-closed vs. graceful-degrade is a deliberate, documented split**: correctness-critical inputs (rule packs, schema validation) fail closed — raise rather than silently return an empty/default result (`RulePackError` docstring, `src/diskarchiver/config.py:104-113`). Optional platform capability probes degrade gracefully instead (e.g. `resolve_device_node` defaults to identity, `inhibit_sleep` no-ops when absent — `tests/conftest.py:101-108`). When adding a new failure path, decide explicitly which posture applies and say so in the docstring/comment.
- Long-running commands that own a writer thread wrap the pipeline call in `try/except Exception`, translate the caught exception into a `click.ClickException` with `raise ... from exc` (preserving the chain), and — before re-raising — perform a best-effort audit write (`UPDATE ... SET status='interrupted'` + `events.emit(...)` + `conn.commit()`) wrapped in `with contextlib.suppress(Exception):` so a failure while recording the failure can never mask the original error. See `src/diskarchiver/commands/scan.py:174-213` for the canonical example; replicate this shape for any new command that owns a `CatalogWriter`.
- Errors during a scan/ingest never leave state in a permanently-broken condition: generations are marked `'interrupted'` (resumable) rather than deleted or left `'running'` forever — this is a hard convention tied to NFR-2 (completeness/liveness under interruption).
- `contextlib.suppress(Exception)` is used narrowly and only around best-effort audit/cleanup code that must not itself crash the error path — not as a general error-swallowing idiom. Do not use it around primary business logic.

## Logging

**Framework:** No `logging` module usage found; the tool has no stdlib-logger-based logging.

**Patterns:**
- All auditable state changes go through `diskarchiver.events.emit(conn, kind, subject, detail=None, actor=DEFAULT_ACTOR)` (`src/diskarchiver/events.py:58`), which performs a **dual write** — one `events` table row plus one JSONL line appended to `<catalog-stem>.events.jsonl` — inside the *caller's own open transaction*, before the caller commits. This is the audit-trail convention (FR-R2/FR-R4): any new mutating operation must call `events.emit(...)` before its `conn.commit()`, using a `kind` string that names the operation (`"scan-open"`, `"scan-interrupted"`, `"selection-compose"`, `"health-halt"`) and a `detail` dict of JSON-serializable context.
- User-facing output goes through `click.echo(line)` via each command's `run()` returning `list[str]` and `cli.py`'s `_echo()` helper (`src/diskarchiver/cli.py:45-47`) — never `print()`.
- No separate structured application logger; the JSONL event sink *is* the log, deliberately placed beside the catalog file (D-16) rather than a conventional log directory.

## Comments

**When to Comment:**
- Comments are dense and consistently explain **why**, tying back to spec identifiers (`FR-*`, `NFR-*`, `D-*`/`D2-*`/`D3-*`, `G*`, `T-*` threat-register IDs) — e.g. nearly every non-trivial line in `src/diskarchiver/selection/rules.py` and `src/diskarchiver/commands/scan.py` cites the requirement it satisfies. When touching this code, preserve or add the relevant spec tag rather than writing a plain restatement of the code.
- Inline `#` comments call out performance-critical rationale explicitly, including regressions caught in production use (e.g. `src/diskarchiver/selection/rules.py:372-378`: "Previously ... ran per file, making a D-file directory cost ~D² (killed a 20k-file dir at 44 min CPU)"). Follow this pattern when fixing a perf bug: state the old behavior, the cost, and the fix in a comment near the fixed code.
- Section-divider comments (`# ── <title> ────...`) partition long modules into logical groups, e.g. `src/diskarchiver/selection/rules.py:184`, `tests/unit/test_selection.py:30/55/101`. Use this style for grouping related functions/tests rather than splitting into many tiny files.

**Docstrings:**
- Every module has a triple-quoted module docstring (first statement) explaining the module's purpose, its correctness rationale, and cross-references to spec IDs/threat-register entries — see `src/diskarchiver/selection/rules.py:1-23`, `src/diskarchiver/events.py:1-23`. New modules must include one.
- Public functions/classes get a docstring: one-line summary, blank line, then rationale/behavior detail. Sphinx-style cross-refs are used (`:func:`, `:class:`, `:data:`, `:mod:`) even though there is no visible Sphinx build config — treat these as the documentation convention regardless (`src/diskarchiver/selection/rules.py:48-56`, `src/diskarchiver/llm/adapters/mock.py:18-29`).
- `Args:`-style docstring sections appear on classes/functions with several constructor knobs (Google-style, not NumPy-style): `MockProvider.__init__` in `src/diskarchiver/llm/adapters/mock.py:21-29`.

## Function Design

**Size:** Functions are allowed to be long when they represent one linear, heavily-audited transaction (e.g. `commands/scan.py`'s `run()` is ~250 lines covering resume logic, health gating, writer lifecycle, and audit events as a single atomic narrative) — the convention favors readability of the full transactional story over splitting into many small private helpers, but pure/composable logic (e.g. `classify_directory`, `sighting_verdict`) IS factored into small, independently-testable pure functions. Split out a pure helper when the logic can be unit-tested without a catalog connection; keep DB-transaction orchestration inline in the command's `run()`.

**Parameters:** Keyword-only parameters (`*,`) are used for optional/rarely-varied knobs on public functions, e.g. `MockProvider.__init__(self, *, enforces_grammar=True, vision=False, ...)` (`src/diskarchiver/llm/adapters/mock.py:31-39`), `HealthMonitor(media_kind, cfg.health_profiles, accept_risk=accept_risk)`. Required positional args stay positional; everything with a sensible default is keyword-only.

**Return Values:** Command `run()` functions return `list[str]` (lines for `cli.py` to echo) rather than printing directly, keeping command implementations testable without a `CliRunner`. Pure classification functions return small frozen dataclasses (`DirVerdict`, `SightingVerdict`) rather than tuples, so fields are named at call sites.

## Module Design

**Exports:** No `__all__` lists observed; modules rely on leading-underscore convention to mark private names, and everything else is importable. Import specific names (`from diskarchiver.selection import rules`, then `rules.KEEP`) rather than `from module import *`.

**Barrel Files:** `__init__.py` files are minimal — `src/diskarchiver/__init__.py` and `src/diskarchiver/commands/__init__.py` expose small shared helpers (`__version__`, `open_catalog`, `resolve_platform`) rather than re-exporting the whole package surface. Package `__init__.py` under feature dirs (`selection/__init__.py`, `scan/__init__.py`, `catalog/__init__.py`) are effectively empty markers — submodules are imported explicitly (`from diskarchiver.selection import rules`), not through the package `__init__`.

---

*Convention analysis: 2026-07-10*
