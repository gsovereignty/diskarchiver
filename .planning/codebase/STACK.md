# Technology Stack

**Analysis Date:** 2026-07-09

## Languages

**Primary:**
- Python 3.13 (`requires-python = ">=3.13"` in `pyproject.toml`) - entire codebase (`src/diskarchiver/`)

**Secondary:**
- TOML - configuration and rule packs (`diskarchiver.toml`, `config/*.toml`)
- SQL (raw, embedded as string literals, no ORM) - catalog schema/queries (`src/diskarchiver/catalog/`)

## Runtime

**Environment:**
- CPython 3.13 (pinned via `.python-version` → `python3.13`)
- Local dev venv is currently Python 3.11.6 based on `python3 --version`, but `pyproject.toml` and `.python-version` require 3.13 — run `uv python install 3.13` / `uv sync` per `README.md` before invoking directly.

**Package Manager:**
- `uv` (per `README.md`: `uv sync`, `uv run pytest`, `uv run diskarchiver`)
- Lockfile: present — `uv.lock`
- Build backend: `hatchling` (`[build-system]` in `pyproject.toml`), wheel packages `src/diskarchiver` (`[tool.hatch.build.targets.wheel]`)

## Frameworks

**Core:**
- `click` >=8.1 - CLI command group and all subcommands (`src/diskarchiver/cli.py`, `src/diskarchiver/commands/*.py`)
- stdlib `sqlite3` (WAL mode, raw SQL) - catalog persistence (`src/diskarchiver/catalog/db.py`, `src/diskarchiver/catalog/writer.py`, `src/diskarchiver/catalog/migrations.py`)
- stdlib `tomllib` - config and rule-pack parsing (`src/diskarchiver/config.py`)
- `ThreadPoolExecutor` (stdlib `concurrent.futures`) - parallel drive scanning (SPEC §7.2; used in `src/diskarchiver/scan/pipeline.py`)

**Testing:**
- `pytest` >=8.0 - all tests (`tests/unit/`, `tests/integration/`, `tests/chaos/`)
- Custom pytest markers: `slow`, `hardware`, `benchmark` (declared in `pyproject.toml` `[tool.pytest.ini_options]`)

**Build/Dev:**
- `ruff` >=0.6 - lint + format, line-length 100, target `py313`, rule sets `E, F, I, UP, B` (`[tool.ruff]` in `pyproject.toml`)
- `hatchling` - wheel build backend

## Key Dependencies

**Critical:**
- `blake3` >=1.0.9 - the sole integrity hash for every file and rule-pack content hash (SPEC G1; used throughout `src/diskarchiver/scan/hasher.py`, `src/diskarchiver/cas/`, `src/diskarchiver/config.py`)
- `pyexiftool` >=0.5.6 - Python wrapper around the external `exiftool` binary; used as a single long-lived `exiftool -stay_open` process for EXIF/media metadata extraction (`src/diskarchiver/scan/signals.py`, `src/diskarchiver/scan/pipeline.py`) and thumbnail preview extraction (`src/diskarchiver/vision/thumbnails.py`)
- `puremagic` >=2.0 - pure-Python file-type/magic-byte sniffing (referenced in scan signal detection alongside exiftool, `src/diskarchiver/scan/signals.py`)
- `click` >=8.1 - CLI framework, all user-facing commands

**Infrastructure:**
- stdlib `sqlite3` - single-writer/multi-reader catalog database (WAL mode, `busy_timeout=30000`, `foreign_keys=ON`); see `src/diskarchiver/catalog/db.py`
- stdlib `urllib.request` - all local LLM HTTP calls (deliberately zero new HTTP-client dependency); see `src/diskarchiver/llm/adapters/openai_compat.py`, `src/diskarchiver/llm/adapters/ollama_native.py`
- stdlib `subprocess` - external binary invocation (`smartctl`, `exiftool`, `sips`, `ffmpeg`); see `src/diskarchiver/platform/macos.py`, `src/diskarchiver/vision/thumbnails.py`

## Configuration

**Environment:**
- No `.env` file mechanism detected; configuration is entirely TOML-file based
- Default config file: `./diskarchiver.toml` (gitignored — local/machine-specific; see `.gitignore`), overridable via `--config <path>` CLI flag (`src/diskarchiver/cli.py`)
- Baked-in defaults exist for every section so the tool runs with **no** config file present (`src/diskarchiver/config.py`, `Config` dataclass)
- Config sections: top-level `catalog_path` / `destination`, `[health_profiles]`, `[pipeline]`, `[llm]`, `[classify]`, `[vision]`, `[scan]`
- Local operational example present at `diskarchiver.toml` (gitignored, machine-local: points at `catalog_adata.sqlite` and a local MLX endpoint at `http://localhost:8080/v1`)

**Rule packs (versioned, TOML):**
- `config/bundles.toml`, `config/categories.toml`, `config/junk.toml`, `config/sensitive.toml` — shipped, committed rule packs loaded via `load_rule_pack()` in `src/diskarchiver/config.py`; each carries a `version` and a BLAKE3 `content_hash` of its raw bytes for catalog provenance
- `config/taxonomy.md` — human-readable taxonomy documentation (not parsed by code)
- Rule packs fail closed: a missing/malformed pack raises `RulePackError` rather than silently loading empty rules (T-02-01)

**Build:**
- `pyproject.toml` - single source of dependencies, build backend, pytest config, ruff config
- `uv.lock` - locked dependency graph (blake3, click, colorama, iniconfig, packaging, pluggy, puremagic, pyexiftool, pygments, pytest, ruff)

## Platform Requirements

**Development:**
- macOS (Apple Silicon) primary target; Linux/Windows platform adapters exist structurally (`src/diskarchiver/platform/linux.py`, `src/diskarchiver/platform/windows.py`) behind a common `Platform` interface (`src/diskarchiver/platform/base.py`) but macOS (`src/diskarchiver/platform/macos.py`) is the most complete implementation
- External CLI binaries expected on PATH: `exiftool` (metadata/thumbnails), `smartctl` (SMART drive health, from smartmontools), `sips` (macOS-only raster thumbnail decode), `ffmpeg` (video keyframe thumbnail extraction) — all invoked via `subprocess`/`pyexiftool` and all degrade gracefully (reported as "unavailable"/skipped) when absent, never treated as silently healthy
- Local LLM runtime for Tier-2 classification: an OpenAI-compatible server (MLX / LM Studio / llama.cpp / vLLM) or native Ollama, run by the user separately — not a Python dependency of this project

**Production:**
- Single-user local CLI tool; no server/deployment target. Runs directly on the operator's workstation against a user-designated destination directory (plain mounted filesystem, no specific storage hardware assumed — DD-9)
- Requires `staging/`, `INGEST/`, and `archive/` to live on one filesystem so materialization is an atomic rename (DD-3, FR-I8)

---

*Stack analysis: 2026-07-09*
