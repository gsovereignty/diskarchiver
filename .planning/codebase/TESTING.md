# Testing Patterns

**Analysis Date:** 2026-07-10

## Test Framework

**Runner:**
- `pytest` >= 8.0 (dev dependency group in `pyproject.toml`), no plugins beyond core pytest (no `pytest-cov`, `pytest-mock`, or `pytest-asyncio` in `pyproject.toml`/`uv.lock`).
- Config: `[tool.pytest.ini_options]` in `pyproject.toml` — `testpaths = ["tests"]`, plus three custom markers: `slow` (live-endpoint / real-runtime tests), `hardware` (requires real drive/SMART hardware), `benchmark` (throughput/perf).

**Assertion Library:** plain `assert` (pytest's rewritten assert, no `unittest.TestCase`/`assertEqual` anywhere).

**Run Commands:**
```bash
.venv/bin/python -m pytest                       # Run everything, including slow/hardware/benchmark
.venv/bin/python -m pytest -m "not slow"          # The standard fast/CI-safe run (~518 tests green as of 2026-07-10)
.venv/bin/python -m pytest -m "not slow and not hardware and not benchmark"  # Narrowest safe subset
.venv/bin/python -m pytest tests/unit/test_selection.py -q   # Single file
.venv/bin/python -m pytest -k "keep_dominance"    # By name substring
.venv/bin/ruff check src tests                    # Lint gate (must pass alongside tests)
```
No coverage tooling is configured (`pytest-cov` absent) — there is no `--cov` flag or coverage threshold enforced; test-quality gating in this repo is (a) the fast-suite pass/fail count and (b) `ruff check`.

**Note on flakiness:** `tests/integration/test_scale_bench.py::test_dupes_under_30s_at_10m_rows` enforces a hard wall-clock NFR-4 budget (`elapsed < 30.0s`) against a synthetic 10M-row / 4M-object bulk-loaded catalog. This is machine-load-sensitive — a 2026-07-10 local run observed 33.42s (fail) on one pass; treat scale-bench failures as budget/perf regressions to investigate, not automatically as correctness bugs, but do not silently raise the budget without checking for a real regression first. This and `tests/integration/test_throughput_bm.py` are the two performance-budget suites; both run inside the default (non-`slow`) suite, so a fail here fails the "green" bar.

## Test File Organization

**Location:** Three top-level suites plus shared fixtures/helpers:
- `tests/unit/` — pure-logic and single-module tests, DB access limited to an in-memory or `tmp_path`-backed `sqlite3.Connection` via fixtures; no real subprocess/network/filesystem-drive interaction.
- `tests/integration/` — multi-module flows through the CLI (`CliRunner`) or multiple collaborating modules against a real (tmp-path) catalog + filesystem tree; includes the perf/scale suites and the `@pytest.mark.slow` live-endpoint parity tests.
- `tests/chaos/` — kill-and-resume fault-injection tests (`test_kill9_cas_write.py`, `test_kill9_resume.py`, `test_kill9_snapshot.py`, `test_ingest_resume.py`) that simulate hard process termination mid-write and assert the catalog/CAS resume cleanly (NFR-2 completeness-under-interruption).
- `tests/fixtures/` — shared, non-test-prefixed factory modules imported *by* tests, not collected as tests themselves: `catalog_m1.py` (deterministic M1-shape catalog corpus for Phase-3/Tier-2 tests), `multi_drive.py` (synthetic multi-drive source tree + catalog), `scale.py` (bulk row generator for scale-bench), `sensitive_corpus.py` (FR-S11 sensitive-file corpus).
- `tests/conftest.py` — the single shared fixture file for the whole suite (no per-directory `conftest.py` overrides observed).

**Naming:** `test_<module_or_concept>.py`; test functions `def test_<behavior_description>():` in full sentences describing the assertion, e.g. `test_backup_tree_windows_skip_os_peer_documents_keep`, `test_classify_directory_never_returns_skip_junk` (`tests/unit/test_selection.py:77,88`).

**Structure:** Within a test file, tests are grouped under `# ── <section title> ──` divider comments that mirror the module's own section dividers (see `tests/unit/test_selection.py:30,55,101` matching `src/diskarchiver/selection/rules.py:184`).

## Test Structure

**Suite Organization:**
```python
"""Unit tests for the Tier-1 selection rules (Plan 02-04, FR-C9).

Task 2 covers the pure surface: ...
Task 3 covers keep-dominance object-verdict composition ...
"""

from __future__ import annotations

import sqlite3
import pytest

from diskarchiver import config
from diskarchiver.catalog.writer import CatalogWriter
from diskarchiver.selection import rules


@pytest.fixture
def rulepack() -> dict:
    return config.load_rule_pack("junk").sections


# ── vocabulary + skip() guard ──────────────────────────────────────────────────
def test_vocab_is_exact_spec_v1_set() -> None:
    assert rules.SKIP_REASONS == frozenset({"os", "application", "cache", "installer", "junk", "empty"})
```
(`tests/unit/test_selection.py:1-52`)

**Patterns:**
- Setup: prefer pytest fixtures (function-scoped, from `conftest.py` or file-local) over `setUp`/manual construction; local helper functions prefixed `_` build multi-row scenarios inline (e.g. `_seed_drive`, `_add`, `_backup_markers` in `tests/unit/test_selection.py:105-150`) rather than a generic ORM-style factory.
- Teardown: fixtures that open a resource `yield` it and close in a `finally` (`tmp_catalog`, `m1_catalog`, `multi_drive_catalog` all `conn.close()` on teardown — `tests/conftest.py:112-232`). Nothing relies on implicit garbage collection to close sqlite connections.
- Assertion: direct `assert expr` and `with pytest.raises(ValueError): ...` for expected exceptions (`tests/unit/test_selection.py:43-45`). No custom assertion helper library.

## Mocking

**Framework:** No `unittest.mock`/`MagicMock`/`pytest-mock` usage anywhere in `tests/` — this is a deliberate convention. Two techniques substitute for mocking:
1. **Duck-typed fakes** built with `types.SimpleNamespace`, matching the real collaborator's attribute/method shape without importing it, so the fixture stays valid even before the real module exists (`fake_platform`, `mock_preflight_platform` in `tests/conftest.py:66-197`).
2. **`monkeypatch`** (pytest's built-in fixture) for patching module attributes/environment/functions in place — used in `tests/unit/test_config_llm_sections.py`, `test_thumbnails.py`, `test_preflight_probes.py`, `test_sensitive.py`, `test_snapshot.py`, `test_time_machine.py`, `test_events.py`, `test_slug.py`, `test_platform.py`, `test_cli_verbs.py`, `test_excerpt.py`, and several `tests/integration/*` files.
3. **A real fake LLM provider class** — `MockProvider` in `src/diskarchiver/llm/adapters/mock.py` implements the actual `Provider` protocol with deterministic, no-I/O logic (a "test double" shipped in `src/`, not `tests/`, because the CLI/config also select it as a real provider option for offline dry-runs) — see `src/diskarchiver/llm/adapters/mock.py:1-115`.

**Patterns:**
```python
@pytest.fixture
def fake_platform():
    """A deterministic, duck-typed Platform for tests."""
    def _identity(mount: str):
        return types.SimpleNamespace(uuid="FAKE-UUID-0000-0000", ...)
    def _smart(device: str):
        return types.SimpleNamespace(status="unavailable", device_type=None)
    return types.SimpleNamespace(
        volume_identity=_identity,
        query_smart=_smart,
        resolve_device_node=lambda mount: mount,
        mount_source_readonly=_readonly,
        read_birthtime=_birthtime,
        inhibit_sleep=lambda: contextlib.nullcontext(),
    )
```
(`tests/conftest.py:66-109`)

**What to Mock:** OS/hardware boundaries that are expensive, non-deterministic, or physically unavailable in CI — the `Platform` adapter (volume identity, SMART, device-node resolution, sleep-inhibit), destination capability probes (`mock_preflight_platform`), and LLM providers (`MockProvider`).

**What NOT to Mock:** The catalog (sqlite3) and filesystem — both are always real, backed by `tmp_path`/`tmp_catalog`/in-memory sqlite, never mocked out, because correctness assertions need real SQL semantics and real file I/O behavior (e.g. atomic rename, WAL). CAS writes, hashing (BLAKE3), and catalog writer batching are exercised for real.

## Fixtures and Factories

**Test Data:**
```python
@pytest.fixture
def synthetic_tree(tmp_path: Path) -> Path:
    """A synthetic source tree exercising the walk edge cases (FR-S1)."""
    root = tmp_path / "source"
    root.mkdir()
    (root / "small.txt").write_bytes(b"hello world\n")
    ...
    nfd_name = unicodedata.normalize("NFD", "café.txt")
    (root / nfd_name).write_bytes(b"accented name\n")
    (root / "link_to_small.txt").symlink_to(root / "small.txt")
    (root / "broken.link").symlink_to(root / "does-not-exist.dat")
    return root
```
(`tests/conftest.py:32-63`)

Larger corpora are built by dedicated factory modules under `tests/fixtures/` (not fixtures themselves — plain functions, lazily imported *inside* a `conftest.py` fixture body so merely defining the fixture never breaks collection before the real module exists):
- `tests/fixtures/catalog_m1.py::build_m1_catalog` — deterministic, BLAKE3-real-hash catalog corpus modeling the M1 shape (objects/files/tree_instances/classifications), including the two hard-coded force-override rows (`objects.sensitive=1`, `tree_instances.kind='backup:time-machine'`) that every Tier-2 test must never route through the LLM.
- `tests/fixtures/multi_drive.py::generate_multi_drive` — synthetic multi-drive source tree + matching catalog rows for cross-drive dedup/selection tests.
- `tests/fixtures/scale.py` — bulk row generator for the NFR-4 scale-bench (10M files / 4M objects).
- `tests/fixtures/sensitive_corpus.py` — FR-S11 sensitive-file corpus (wallets, seed phrases via `selection/wordlists/`).

**Location:** `tests/fixtures/` for factory functions; `tests/conftest.py` for the pytest fixtures that wrap and expose them.

## Coverage

**Requirements:** None enforced (no `pytest-cov`, no coverage config file, no CI coverage gate found in-repo). Quality bar is: all non-slow tests pass, `ruff check` is clean, and specific NFR budgets (scale-bench, throughput) hold.

**View Coverage:**
```bash
# Not configured. To ad-hoc measure, install pytest-cov first:
uv pip install pytest-cov
.venv/bin/python -m pytest -m "not slow" --cov=diskarchiver --cov-report=term-missing
```

## Test Types

**Unit Tests (`tests/unit/`):** Pure-function and single-module behavior; DB-touching unit tests use `tmp_catalog`/`m1_catalog` fixtures (real sqlite, `tmp_path`-backed) rather than a mocked connection. Examples: `tests/unit/test_selection.py` (rules), `tests/unit/test_treehash.py`, `tests/unit/test_placement_rules.py`, `tests/unit/test_cas_store.py`.

**Integration Tests (`tests/integration/`):** Full CLI-verb or multi-module flows via `CliRunner` (`cli_runner` fixture, `tests/conftest.py:26-29`) or direct multi-module orchestration against a real tmp catalog + tmp destination tree (`cas_dest` fixture). Examples: `tests/integration/test_gate1_approval.py`, `test_m1_gate.py`, `test_ingest.py`, `test_scan_fixture.py`, `test_two_adapter_parity.py` (the sole `@pytest.mark.slow` cross-runtime parity test, skips cleanly when localhost LLM endpoints are unreachable rather than failing).

**E2E Tests:** `tests/integration/test_skeleton_e2e.py` runs the walking-skeleton register→attach→scan→status flow end-to-end through the CLI in-process; there is no separate browser/subprocess E2E framework — "E2E" here means full CLI-verb chain via `CliRunner`, still in-process.

**Chaos/Fault-injection (`tests/chaos/`):** Simulate a killed process mid-write (`os.kill9`-style termination or equivalent) and assert the catalog/CAS resumes correctly on the next run — `test_kill9_cas_write.py`, `test_kill9_resume.py`, `test_kill9_snapshot.py`, `test_ingest_resume.py`. Also `tests/integration/test_health_faultinject.py` for SMART/read-error fault injection via the duck-typed `Platform` fake.

**Benchmark Tests:** `tests/integration/test_scale_bench.py` and `tests/integration/test_throughput_bm.py` assert hard wall-clock NFR budgets against bulk-loaded synthetic catalogs (millions of rows) — marked with the `benchmark` pytest marker in some cases but currently run inside the default (non-`slow`) suite; see the flakiness note above.

## Common Patterns

**Async Testing:** Not applicable — the codebase has no `asyncio`; concurrency is `ThreadPoolExecutor`/threading only (per `CLAUDE.md` stack). Threaded writer behavior (`CatalogWriter`) is tested by calling its public `start()`/`submit()`/`close()` synchronously and asserting on committed rows afterward, not by awaiting anything.

**Error Testing:**
```python
def test_skip_rejects_unvocabularied_reason() -> None:
    with pytest.raises(ValueError):
        rules.skip("bogus")
```
(`tests/unit/test_selection.py:43-45`)

`click.ClickException` paths are asserted through `CliRunner` result objects (`result.exit_code`, `result.output`) rather than catching the exception directly, matching how a real user would observe the failure — see the `cli_runner` fixture (`tests/conftest.py:26-29`) and its use across `tests/unit/test_cli_verbs.py` and `tests/integration/test_*` command tests.

---

*Testing analysis: 2026-07-10*
