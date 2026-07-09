# Testing Patterns

**Analysis Date:** 2026-07-09

## Test Framework

**Runner:**
- `pytest` >= 8.0 (declared in `pyproject.toml` `[dependency-groups] dev`)
- Config: `[tool.pytest.ini_options]` in `pyproject.toml` — `testpaths = ["tests"]`

**Assertion Library:**
- Plain `assert` statements (pytest's assertion rewriting) — no `unittest.TestCase`, no third-party assertion library (e.g. no `pytest-assume`, no `hamcrest`).

**Run Commands:**
```bash
uv run pytest                          # Run all tests
uv run pytest -m "not slow"            # Skip chaos/slow tests
uv run pytest -m "not hardware"        # Skip tests needing real drive/SMART hardware
uv run pytest -m "not benchmark"       # Skip throughput/perf benchmarks
uv run pytest tests/unit               # Run only unit tests
uv run pytest tests/integration        # Run only integration tests
uv run pytest tests/chaos              # Run only chaos/kill-9 tests (slow)
uv run pytest -k test_name             # Run a single test by name
```
No coverage tool (`pytest-cov`, `coverage.py`) is configured — no coverage command exists in this repo.

## Test File Organization

**Location:**
- Fully separated from source: all tests live under `tests/`, mirroring feature areas rather than mirroring `src/diskarchiver/` package structure 1:1. There is no co-location of `test_*.py` next to implementation files.

**Directory layout:**
```
tests/
├── conftest.py          # Shared fixtures for the whole suite
├── unit/                 # Pure-logic tests — 1 module/concept per file, e.g.
│                          #   test_cas_store.py, test_disposition.py, test_platform.py
├── integration/           # Cross-module / CLI-level tests via CliRunner or real sqlite
│                          #   e.g. test_capture_command.py, test_dedup.py, test_m1_gate.py
├── chaos/                 # kill -9 / crash-injection invariant tests (pytest.mark.slow)
│                          #   e.g. test_kill9_cas_write.py, test_ingest_resume.py
└── fixtures/              # Test-only data/corpus factories, imported lazily
                            #   e.g. catalog_m1.py, multi_drive.py, scale.py, sensitive_corpus.py
```

**Naming:**
- Test files: `test_<subject>.py`, subject matches the module/concept under test, not necessarily the exact source filename (e.g. `test_dir_decisions.py`, `test_tree_verdict_propagation.py` test logic spread across `disposition/` and `classify/`).
- Test functions: `test_<behavior>_<expected_outcome>` in full sentences describing the guarantee under test, e.g. `test_stage_object_never_stage_known_does_not_rewrite`, `test_finalize_published_temp_integrity_error_unlinks_temp`, `test_get_provider_rejects_non_localhost_host`. Prefer this long-descriptive-name style over terse names — the test name should read as a spec assertion on its own.

## Test Structure

**Suite Organization (flat function-per-test, no test classes):**
```python
def test_stage_object_publishes_and_rehashes_equal(cas_dest):
    staging_root = _staging(cas_dest)
    content = b"hello cas world\n" * 200
    digest = _digest(content)
    src = cas_dest / "src.bin"
    src.write_bytes(content)

    result = store.stage_object(os.fspath(src), staging_root, digest)

    assert result.published is True
    assert result.already_known is False
    assert result.hash == digest
    assert result.size == len(content)
    final = store.cas_object_path(staging_root, digest)
    assert os.path.exists(final)
    assert _digest(Path(final).read_bytes()) == digest
    assert _tmps_in_shard(staging_root, digest) == []
```
(from `tests/unit/test_cas_store.py`)

**Patterns:**
- Arrange/Act/Assert with a visible blank-line separation between arrange and act — no explicit `# Arrange`/`# Act`/`# Assert` comment markers; the blank line does the job.
- Small module-private helper functions (`_digest`, `_staging`, `_tmps_in_shard`, `_query`, `_seed_preflight_pass`, `_build_src`) at the top of each test file factor out repeated setup/query logic specific to that file — not shared across files unless promoted to `conftest.py` or `tests/fixtures/`.
- No explicit teardown in most tests — relies on pytest's `tmp_path` fixture for automatic cleanup; fixtures that open real resources (DB connections) use `try/finally` with `yield` to guarantee `conn.close()` (see `tmp_catalog`, `m1_catalog`, `multi_drive_catalog` in `tests/conftest.py`).

## Mocking

**Framework:** No `unittest.mock` / `pytest-mock` library in dependencies. Two distinct mocking strategies are used instead:

1. **`monkeypatch` fixture** (pytest built-in) for patching module attributes/functions at the specific dotted path:
```python
monkeypatch.setattr("diskarchiver.platform.macos.shutil.which", lambda name: None)
monkeypatch.setattr(
    "diskarchiver.platform.get_platform", lambda: fake_platform, raising=False
)
```
(from `tests/unit/test_platform.py` and `tests/integration/test_capture_command.py`)

2. **Duck-typed fake objects** via `types.SimpleNamespace` for anything with a multi-method interface (platform adapters, preflight probes) — built as pytest fixtures returning a `SimpleNamespace` whose attributes are plain functions/lambdas matching the real interface's shape, with no import of the real interface module (so fixture definition never breaks if the real module doesn't exist yet). See `fake_platform` and `mock_preflight_platform` in `tests/conftest.py`.

3. **Dedicated in-repo mock implementations** for larger interfaces: `MockProvider` in `src/diskarchiver/llm/adapters/mock.py` is a real, shippable implementation of the `Provider` protocol (selectable via config, not just test-only) — deterministic, network-free, with test-controlling knobs (`malformed_ids`, `enforces_grammar`) documented directly on the constructor. This is the pattern to follow for any new pluggable-backend interface: ship a first-class deterministic mock adapter alongside the real ones, rather than mocking with a generic mocking library.

**What to Mock:**
- OS/platform-dependent calls (`shutil.which`, SMART queries, volume identity) — always through the `Platform` duck-type fixture, never real hardware in unit/integration tests.
- LLM backends — always `MockProvider`, selected via config string (`test_get_provider_selects_mock_by_config_alone`), never a real network call in tests (`LocalHostError` actively rejects non-loopback hosts even if attempted).
- Time — fixed ISO-8601 UTC constants at module level in test files needing determinism, e.g. `_NOW = "2026-07-07T00:00:00Z"` in `tests/integration/test_capture_command.py`.

**What NOT to Mock:**
- SQLite: tests use real `sqlite3.Connection` objects against real (tmp_path-backed or in-memory) catalog files with real migrations applied (`tmp_catalog` fixture) — never a mocked DB layer.
- The filesystem: tests write real files under `tmp_path` and assert on real `os.stat`/`os.path.exists` results (e.g. verifying inode/mtime unchanged to prove no-rewrite) rather than mocking `os` calls.
- BLAKE3 hashing: always the real `blake3` library computing real digests — hash mismatches are simulated by injecting a *fake `hash_fn` callable* (dependency injection), not by mocking the `blake3` module itself.

## Fixtures and Factories

**Test Data:**
```python
@pytest.fixture
def cas_dest(tmp_path: Path) -> Path:
    """A single-filesystem CAS/ingest destination root under ``tmp_path``."""
    dest = tmp_path / "dest"
    for sub in ("staging", "INGEST", "archive"):
        (dest / sub).mkdir(parents=True, exist_ok=True)
    return dest
```
(from `tests/conftest.py`)

Fixture factories that need parametrized behavior return a `make(...)` closure rather than a fixed object, so a single fixture can serve many test-specific configurations:
```python
@pytest.fixture
def mock_preflight_platform():
    def make(*, force_exdev: bool = False, force_degrade: bool = False):
        ...
        return types.SimpleNamespace(probe_destination=probe_destination)
    return make
```
Call sites do `mock_preflight_platform(force_exdev=True)` inside the test body.

**Location:**
- Cross-cutting fixtures: `tests/conftest.py` (`cli_runner`, `synthetic_tree`, `fake_platform`, `tmp_catalog`, `cas_dest`, `mock_preflight_platform`, `m1_catalog`, `multi_drive_catalog`).
- Larger synthetic-corpus factories (not simple fixtures — deterministic multi-row catalog builders): `tests/fixtures/catalog_m1.py` (M1-shape catalog with `objects`/`files`/`tree_instances`/`classifications`), `tests/fixtures/multi_drive.py` (real on-disk multi-drive source tree + catalog rows), `tests/fixtures/scale.py`, `tests/fixtures/sensitive_corpus.py`.
- These factory modules are imported **lazily inside the fixture body** (`from fixtures.catalog_m1 import build_m1_catalog` inside the fixture function, not at module top), specifically so that merely defining/collecting the fixture never breaks if the target module doesn't exist yet during incremental development — documented explicitly in `tests/conftest.py`'s module docstring. Follow this pattern for any fixture referencing a not-yet-stable module.
- Determinism is a hard requirement for synthetic corpora: fixed timestamps (`_TS` constant), real BLAKE3 digests of fixed content labels, fixed sizes — so exact row counts are asserted byte-reproducibly across runs (see `tests/fixtures/catalog_m1.py` docstring).

## Coverage

**Requirements:** None enforced — no `pytest-cov`, no coverage threshold configured anywhere in `pyproject.toml`.

**View Coverage:**
Not applicable — no coverage tooling installed. If needed, add `pytest-cov` to the `dev` dependency group and run `uv run pytest --cov=diskarchiver`.

## Test Types

**Unit Tests (`tests/unit/`):**
- Scope: single module or tight cluster of pure functions (e.g. `test_cas_store.py` tests only `cas/store.py`; `test_disposition.py`, `test_placement_rules.py`, `test_dir_decisions.py` test the `disposition`/`classify` rule logic in isolation).
- Approach: real filesystem under `tmp_path`, real hashing, injected fault-simulation callables; no real DB in most unit tests unless the fixture is `tmp_catalog`.

**Integration Tests (`tests/integration/`):**
- Scope: full CLI command lifecycles through `click.testing.CliRunner` invoking `diskarchiver.cli.main` in-process, or multi-module flows against a real sqlite catalog file (e.g. `test_capture_command.py`, `test_ingest.py`, `test_dedup.py`, `test_m1_gate.py`, `test_multivolume.py`).
- Approach: builds a real source tree fixture (`_build_src`), a real destination (`cas_dest`), seeds catalog state directly via raw SQL (`_seed_preflight_pass`), invokes the CLI, then asserts on both CLI output/exit-code and post-run catalog/filesystem state.
- Fault-injection tests: `test_read_errors.py`, `test_writer_failure.py`, `test_health_faultinject.py` simulate mid-run failures via injected callables/monkeypatch rather than real I/O errors.

**E2E Tests:**
- `tests/integration/test_skeleton_e2e.py` is the closest to a full end-to-end walkthrough (attach → scan → capture → status across the walking-skeleton milestone) — still runs in-process via `CliRunner`, no external process/framework (no Playwright/Selenium-equivalent — this is a CLI tool, not a web app).

**Chaos Tests (`tests/chaos/`, marked `pytest.mark.slow`):**
- A distinct third category beyond unit/integration: real **subprocess** kill-9 crash injection to prove on-disk atomicity invariants under an actual process kill, not a simulated exception.
- Pattern: the test file embeds a standalone Python "runner" script as a string (`_RUNNER` in `test_kill9_cas_write.py`), launches it via `subprocess`, artificially slows the write path (per-chunk `time.sleep`) to widen the crash window deterministically, waits for a `.tmp-*` sibling to appear on disk, sends `kill -9` to the subprocess, then asserts the invariant (no partial-final object, at most one recoverable temp, DB row still `pending`) — followed by a clean relaunch to prove resumability.
- Run selectively: excluded by default from fast local loops via `-m "not slow"`; run explicitly (`pytest tests/chaos` or full suite without the marker filter) before anything touching CAS/ingest/capture crash-safety.

## Common Patterns

**Async Testing:**
Not applicable — no `asyncio`/`async def` in the codebase; concurrency uses `ThreadPoolExecutor` (per `CLAUDE.md` stack decision), tested synchronously by asserting on final state after the executor completes.

**Error Testing:**
```python
def test_stage_object_integrity_error_leaves_no_final_no_temp(cas_dest):
    ...
    def corrupting(path, size):  # noqa: ARG001 — fault-injection seam
        return b"\x00" * 32

    with pytest.raises(store.IntegrityError) as exc:
        store.stage_object(os.fspath(src), staging_root, digest, hash_fn=corrupting)

    assert exc.value.expected_hex == digest.hex()
    final = store.cas_object_path(staging_root, digest)
    assert not os.path.exists(final)
    assert _tmps_in_shard(staging_root, digest) == []
```
(from `tests/unit/test_cas_store.py`) — always inject the fault via a dependency-injected callable parameter (`hash_fn=corrupting`), capture the raised exception with `as exc` to assert on its typed fields, and assert BOTH the exception content AND the resulting on-disk/DB state (no partial artifacts left behind).

**Parametrized Testing:**
```python
@pytest.mark.parametrize("cls", [LinuxPlatform, WindowsPlatform])
def test_...(cls):
    ...
```
(from `tests/unit/test_platform.py`) — used sparingly, mainly for exercising the same contract across multiple `Platform` adapter implementations.

---

*Testing analysis: 2026-07-09*
