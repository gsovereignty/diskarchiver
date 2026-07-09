# Coding Conventions

**Analysis Date:** 2026-07-09

## Naming Patterns

**Files:**
- Modules are `snake_case.py`, grouped into feature packages: `src/diskarchiver/cas/`, `src/diskarchiver/catalog/`, `src/diskarchiver/classify/`, `src/diskarchiver/disposition/`, `src/diskarchiver/llm/`, `src/diskarchiver/scan/`, `src/diskarchiver/platform/`, `src/diskarchiver/vision/`, `src/diskarchiver/feedback/`, `src/diskarchiver/commands/`.
- CLI subcommand implementations live one-per-file in `src/diskarchiver/commands/` named after the verb: `src/diskarchiver/commands/capture.py`, `src/diskarchiver/commands/ingest.py`, `src/diskarchiver/commands/classify.py`, `src/diskarchiver/commands/scan.py`, `src/diskarchiver/commands/status.py`. The CLI wiring itself (click group + option/argument declarations) lives centrally in `src/diskarchiver/cli.py`, which imports and dispatches to each command module's `run()`.
- Platform adapters follow one-file-per-OS: `src/diskarchiver/platform/base.py` (interface), `src/diskarchiver/platform/macos.py`, plus stub adapters for Linux/Windows referenced from tests (`LinuxPlatform`, `WindowsPlatform`).
- LLM backend adapters live under `src/diskarchiver/llm/adapters/`, one file per runtime: `openai_compat.py`, `ollama_native.py`, `mock.py`.

**Functions:**
- `snake_case`, verb-first, describing the action: `stage_object`, `finalize_published_temp`, `classify_directory`, `compose_object_dispositions`, `cas_object_path`, `is_staged`.
- Private/internal helpers prefixed with a single underscore: `_copy`, `_verify_and_publish`, `_digest`, `_staging`, `_install_fake_platform`.
- Pure predicate/query helpers read like the question they answer: `is_staged`, `reason_precedence`.

**Variables:**
- `snake_case` throughout; no Hungarian notation or type-suffix conventions.
- Byte-size and cutoff constants are `_UPPER_SNAKE` module-level with a unit suffix: `_COPY_CHUNK_BYTES`, `LARGE_FILE_BYTES`, `DEFAULT_MULTITHREAD_CUTOFF_BYTES`. Suffix the unit (`_BYTES`, `_S` for seconds) whenever a bare number would be ambiguous.
- Loop/temp variables stay short (`fd`, `tmp`, `out`, `src`) only inside small local scopes; anything crossing more than ~10 lines gets a descriptive name.

**Types:**
- `PascalCase` for classes and dataclasses: `StageResult`, `DirVerdict`, `CatalogWriter`, `Capabilities`, `MockProvider`.
- Exception classes are `PascalCase` ending in `Error`, always subclassing the narrowest sensible stdlib base (`Exception`, `RuntimeError`, `ValueError`) rather than a project-wide base exception — there is no single project exception hierarchy. Examples: `IntegrityError(Exception)` in `src/diskarchiver/cas/store.py`, `SnapshotError(Exception)` in `src/diskarchiver/snapshot.py`, `SensitiveInManifestError(RuntimeError)` in `src/diskarchiver/disposition/manifest.py`, `LocalHostError(ValueError)` in `src/diskarchiver/llm/adapters/openai_compat.py` and `ollama_native.py`, `CatalogTooNewError(RuntimeError)` in `src/diskarchiver/catalog/migrations.py`, `RulePackError(Exception)` in `src/diskarchiver/config.py`, `SchemaError(Exception)` in `src/diskarchiver/llm/validate.py`.
- `Protocol` (from `typing`) is used for the one structural interface in the codebase — `Provider` in `src/diskarchiver/llm/protocol.py` — rather than an ABC. Duck-typing (`types.SimpleNamespace`) is preferred over Protocol/ABC everywhere else, especially in test fixtures (see `fake_platform` in `tests/conftest.py`).

## Code Style

**Formatting:**
- No `black`/formatter config found; `ruff` is configured for both linting and (implicitly) style enforcement via `[tool.ruff]` in `pyproject.toml`.
- Line length: **100** characters (`line-length = 100`).
- Target Python version: **py313** (`target-version = "py313"`), matching the `requires-python = ">=3.13"` in `[project]`.

**Linting:**
- Ruff rule sets enabled (`[tool.ruff.lint] select`): `E` (pycodestyle errors), `F` (pyflakes), `I` (isort/import sorting), `UP` (pyupgrade — modern syntax), `B` (bugbear — common bug patterns).
- `# noqa` is used sparingly (10 occurrences across `src/`) and always with an inline justification comment, e.g. `# noqa: ARG001 — fault-injection seam`, `# noqa: ARG001 — verdict is knob-driven, not path-driven`. Follow this pattern: never a bare `# noqa`.
- Every module in `src/` opens with `from __future__ import annotations` — apply this to every new module for consistent lazy-evaluated type hints (required for `X | Y` union syntax compatibility and forward references).

## Import Organization

**Order (ruff `I` / isort-style, observed consistently):**
1. `from __future__ import annotations` (always first, always present)
2. stdlib imports (`os`, `sqlite3`, `uuid`, `contextlib`, `dataclasses`, `datetime`, `pathlib`, `typing`, `collections.abc`)
3. third-party imports (`click`, `blake3`, `pytest`)
4. first-party `diskarchiver` imports — absolute (`from diskarchiver.scan import hasher`) in `src/`, and relative (`from .. import events`, `from . import open_catalog`) within `src/diskarchiver/commands/` since those modules sit one package-level deep and reference siblings/parents directly.

**Path Aliases:**
- None — no `sys.path` hacks or import aliasing beyond the standard `src/` layout declared in `[tool.hatch.build.targets.wheel] packages = ["src/diskarchiver"]`. Tests import the installed package as `diskarchiver.*` (editable install via `uv`), and test-only fixture helpers as bare `fixtures.*` (see `from fixtures.catalog_m1 import build_m1_catalog` in `tests/conftest.py`, resolved via `tests/` being on `sys.path` through pytest's rootdir insertion).

## Error Handling

**Patterns:**
- Narrow, purpose-built exception classes per failure domain rather than a shared base — each carries only the fields relevant to its failure (e.g. `IntegrityError` in `src/diskarchiver/cas/store.py` carries `expected_hex`/`actual_hex` hex-digest strings, never raw bytes, citing a security rule directly in the docstring: "V7: logs/errors carry hex + path only, never content").
- Fail-safe defaults over exceptions where possible: `Capabilities` (`src/diskarchiver/llm/protocol.py`) defaults every capability to the pessimistic value (`enforces_grammar=False`, `tokens_per_sec=None`) rather than raising when unprobed.
- Closed-vocabulary guards raise `ValueError` immediately at the boundary rather than allowing an invalid value to propagate: `skip()` in `src/diskarchiver/disposition/rules.py` raises `ValueError` for any reason string outside the frozen `SKIP_REASONS` set, citing the specific threat-register id in the docstring (`T-02-04-05`).
- Crash-safety / atomicity is enforced with a strict temp-file-then-`os.replace` pattern: write to a `.tmp-*` sibling, `fsync`, verify, then atomic rename — never write directly to the final path. See `_verify_and_publish` and `hash_and_tee_temp` in `src/diskarchiver/cas/store.py`. On any `OSError` during the write, the partial temp is unlinked before the exception is re-raised (never left as debris).
- CLI-boundary errors are translated to `click.ClickException` (see `commands/ingest.py`, `commands/capture.py`) so the user sees a clean CLI-level message rather than a raw traceback; lower layers still raise typed exceptions (`IntegrityError`, `SnapshotError`, etc.) that the command layer catches and translates.
- Docstrings consistently state the exact raise condition and reference the relevant SPEC/design-decision ID (e.g. "Raises `SnapshotError` on any failure so the caller aborts BEFORE any..." in `src/diskarchiver/snapshot.py`) — follow this pattern for new error paths so intent stays traceable to the contract.

## Logging

**Framework:** No `logging` module usage in the general codebase (`grep` found no `import logging` outside two disposition modules' docstrings/comments referencing the concept). Structured logging is instead a first-class, deliberately-designed audit mechanism.

**Patterns:**
- All state-changing operations are recorded through `src/diskarchiver/events.py`'s `emit()` function — a dual-write inside the caller's open DB transaction: one row in the `events` SQLite table AND one JSONL line appended to `<catalog-stem>.events.jsonl` alongside the catalog file. The JSONL write happens **before** commit, so a JSONL failure aborts the whole operation and rolls back the DB row — this guarantees the event-row count and JSONL-line count never diverge (no audit-trail gap, FR-R2/FR-R4).
- Do not add ad-hoc `print()` or `logging.info()` calls for state changes — route them through `events.emit(conn, kind, subject, detail)` so they participate in the audit trail and are queryable from the catalog.
- Diagnostic/progress output for the user goes through `click.echo` in the command layer, not logging.

## Comments

**When to Comment:**
- Module-level docstrings are mandatory and substantial — every module opens with a docstring explaining *why* the module exists, which SPEC requirement/design-decision/threat-register ID it satisfies, and what invariant it upholds. Cite IDs directly, e.g. `FR-I1/FR-I4/D2-15`, `NFR-1/DD-5`, `G1`, `T-02-04-05`. New modules should follow this pattern — do not write bare one-line docstrings for anything touching correctness, safety, or the audit trail.
- Inline comments explain *why*, not *what* — e.g. `# never-stage-known: no re-copy, so inode + mtime are unchanged` rather than restating the assertion. Use inline comments to tie a specific line back to a spec clause when the connection isn't obvious from the code alone.
- `#:` Sphinx-style attribute comments annotate module-level constants and dataclass fields so they render as documented attributes: `#: Byte-copy chunk for the source→temp copy in :func:\`stage_object\`.` above `_COPY_CHUNK_BYTES` in `src/diskarchiver/cas/store.py`.

**Docstrings:**
- Google/NumPy-hybrid narrative style (not strict Args/Returns blocks everywhere, but `Args:` sections do appear for public constructors, e.g. `MockProvider.__init__` in `src/diskarchiver/llm/adapters/mock.py`).
- Cross-references use reST role syntax: `:class:\`IntegrityError\``, `:func:\`stage_object\``, `:mod:\`multi_drive\``. Follow this for any new cross-module reference in a docstring.
- Function docstrings state the contract in the first line (one-sentence summary), then an expanded paragraph covering edge cases, ordering guarantees, and safety invariants — see `stage_object`, `finalize_published_temp`, `_verify_and_publish` in `src/diskarchiver/cas/store.py` for the canonical shape to replicate.

## Function Design

**Size:** Functions are kept focused on one operation; larger files (e.g. `src/diskarchiver/platform/base.py` at 507 lines, `src/diskarchiver/cli.py` at 478 lines) are large because they aggregate many small, single-purpose functions/commands, not because individual functions are long.

**Parameters:**
- Keyword-only parameters (`*,`) are used for anything beyond the primary positional subject, to prevent positional-argument confusion at call sites: `def stage_object(src_path, staging_root, expected_hash, *, hash_fn=hasher.hash_file)`.
- Dependency-injection-style default parameters are the standard seam for testability/fault-injection rather than mocking frameworks: `hash_fn: HashFn = hasher.hash_file` lets tests pass a `corrupting` callable to simulate integrity failures (see `test_stage_object_integrity_error_leaves_no_final_no_temp` in `tests/unit/test_cas_store.py`).
- Type hints are mandatory on every parameter and return value, using PEP 604 union syntax (`str | None`) enabled by `from __future__ import annotations`.

**Return Values:**
- Multi-field results are returned as frozen dataclasses rather than tuples or dicts, so fields are named and immutable: `StageResult(hash, size, already_known, published)` in `src/diskarchiver/cas/store.py`, `DirVerdict(verdict, reason, rule_id)` in `src/diskarchiver/disposition/rules.py`.
- Boolean outcome flags are named for what they assert, not generic (`already_known`, `published`) — avoid generic `success`/`ok` flags when a more specific name communicates the actual state transition.

## Module Design

**Exports:** No `__all__` lists observed; modules rely on leading-underscore convention (`_copy`, `_verify_and_publish`) to mark internal-only names. Public API is whatever lacks a leading underscore.

**Barrel Files:** `src/diskarchiver/commands/__init__.py` acts as a small shared-helper module for the command layer (exposes `open_catalog`, imported via `from . import open_catalog` in sibling command modules) rather than a full re-export barrel. Feature packages (`cas/`, `catalog/`, `classify/`, `disposition/`, `llm/`) are imported by submodule path (`from diskarchiver.cas import store`), not via package-level re-exports — follow this pattern rather than adding re-exports to `__init__.py` files.

---

*Convention analysis: 2026-07-09*
