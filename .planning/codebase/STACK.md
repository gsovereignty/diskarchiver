# Technology Stack

**Analysis Date:** 2026-07-10

## Languages

**Primary:**
- Python 3.13 (`requires-python = ">=3.13"` in `pyproject.toml`) - entire codebase under `src/diskarchiver/`

**Secondary:**
- TOML - rule packs / config (`config/*.toml`, `diskarchiver.toml`)
- SQL - catalog schema (`src/diskarchiver/catalog/schema.sql`, `schema_m1.sql`, `schema_dir_decisions.sql`, `schema_scan_exclude.sql`)
- Markdown - normative taxonomy doc (`config/taxonomy.md`), spec (`SPEC.md`)

## Runtime

**Environment:**
- CPython 3.13, installed via `uv python install 3.13` (per `README.md`)
- Local venv present at `.venv/lib/python3.13` (gitignored)
- No `.python-version` file present — version pin lives solely in `pyproject.toml`'s `requires-python`

**Package Manager:**
- `uv` (per `README.md`: `uv sync`, `uv run pytest`, `uv run diskarchiver`)
- Lockfile: present — `uv.lock` (committed)

## Frameworks

**Core:**
- `click` >=8.1 - CLI command group and all subcommands (`src/diskarchiver/cli.py`)
- stdlib `sqlite3` - catalog persistence, WAL mode, raw SQL, no ORM (`src/diskarchiver/catalog/db.py`)
- stdlib `tomllib` - TOML config/rule-pack parsing (`src/diskarchiver/config.py`)

**Testing:**
- `pytest` >=8.0 - test runner (`pyproject.toml` dev group)
  - Custom markers: `slow`, `hardware` (requires real drive/SMART hardware), `benchmark` (`pyproject.toml` `[tool.pytest.ini_options]`)
  - Test root: `tests/` (`testpaths = ["tests"]`)

**Build/Dev:**
- `ruff` >=0.6 - linting (`pyproject.toml` `[tool.ruff]`: line-length 100, target `py313`, rule sets `E, F, I, UP, B`)
- `hatchling` - build backend (`[build-system]`), packages `src/diskarchiver`

## Key Dependencies

**Critical (declared in `pyproject.toml` `[project.dependencies]`):**
- `blake3` >=1.0.9 - sole hashing algorithm for file integrity/dedup (BLAKE3-256), used throughout `src/diskarchiver/scan/hasher.py`, `cas/`
- `click` >=8.1 - CLI framework, entry point `diskarchiver = "diskarchiver.cli:main"`
- `puremagic` >=2.0 - MIME/type sniffing (pure-Python, no libmagic dependency) used in `src/diskarchiver/scan/signals.py`
- `pyexiftool` >=0.5.6 - Python wrapper (`ExifToolHelper`) around the external `exiftool` binary; long-lived `-stay_open` process reused across a whole drive scan (`src/diskarchiver/scan/signals.py`, `src/diskarchiver/scan/pipeline.py`)

**Transitive (from `uv.lock`, pulled in by the above/dev deps):**
- `colorama`, `iniconfig`, `packaging`, `pluggy`, `pygments` - pytest/click support libs

**Planned but not yet a declared dependency:**
- `watchdog` - SPEC §7.2 names this for the `INGEST/` living-archive watch service; no import of `watchdog` found anywhere in `src/diskarchiver/` and it is absent from `pyproject.toml`/`uv.lock` — the watch service is not yet implemented
- `smartmontools` is an external system binary (`smartctl`), not a Python dependency (see below)

## External Binaries (not Python packages, invoked via `subprocess`)

- **`exiftool`** - required for EXIF/QuickTime metadata extraction and embedded-thumbnail extraction
  - Wrapped by `pyexiftool`'s `ExifToolHelper` in `src/diskarchiver/scan/signals.py` (`ExifBatch`, one long-lived `-stay_open` process per drive)
  - Also invoked directly via `subprocess` in `src/diskarchiver/vision/thumbnails.py` (`exiftool -b -ThumbnailImage/-PreviewImage`)
  - Absence is tolerated gracefully: `ExifBatch.available` is `False` when the process fails to start (`src/diskarchiver/scan/signals.py:159`)
- **`smartctl`** (from `smartmontools`) - drive health probing (SMART tri-state: healthy/degraded/unavailable)
  - Invoked via `subprocess.run(["smartctl", "--json", "-H", "-d", dtype, device], ...)` in `src/diskarchiver/platform/macos.py:277`
  - Absence tolerated: `shutil.which("smartctl") is None` short-circuits to `unavailable`, never treated as healthy (`src/diskarchiver/platform/macos.py:269`)
  - Linux/Windows adapters (`src/diskarchiver/platform/linux.py`, `src/diskarchiver/platform/windows.py`) document the same intended parity but are structural stubs — full parity is deferred (per user memory: "Phase 3 Ollama deferred" note and SPEC NFR-12 open item)

## Configuration

**Environment:**
- No `.env` files present in the repo
- Runtime config is a single TOML file, `diskarchiver.toml` (gitignored — "Local config (defaults are baked in; a real config is user/machine-local)" per `.gitignore`), loaded via `--config` CLI flag (default `./diskarchiver.toml`, falls back to baked-in defaults per D-15/D-16 in `src/diskarchiver/cli.py`)
- Config loader: `src/diskarchiver/config.py` — fail-closed on `FileNotFoundError` / `tomllib.TOMLDecodeError`, supports a base + user-overlay deep-merge (`tomllib.load`)
- Rule packs (TOML, versioned, loaded via `config.load_rule_pack`):
  - `config/bundles.toml` - directory-suffix bundle rules (FR-S7)
  - `config/categories.toml` - extension → kind map, Tier-1 category routing (FR-C2)
  - `config/junk.toml` - junk-file exclusion patterns (FR-S6)
  - `config/sensitive.toml` - sensitive-file detection (wallets/keys/credentials, FR-S11) — content-sniff bounded to 64 KiB / files ≤1 MiB
  - `config/taxonomy.md` - normative archive folder taxonomy, embedded in Tier-2 LLM prompts (FR-C1)

**Build:**
- `pyproject.toml` - single source of build/lint/test config (PEP 621 `[project]`, `[tool.hatch]`, `[tool.pytest.ini_options]`, `[tool.ruff]`)
- `uv.lock` - resolved dependency lock, committed to git

## Platform Requirements

**Development:**
- macOS (Apple Silicon) primary target; developer machine confirmed running Darwin
- `uv` for Python provisioning and dependency management
- `exiftool` and `smartctl` (`smartmontools`) expected on `PATH` for full functionality; both degrade gracefully when absent

**Production:**
- Single-user local CLI tool — no server deployment, no CI/CD pipeline configured (no `.github/workflows`, no other CI config found in repo root)
- Destination archive is any plain mounted directory (no storage hardware/filesystem assumptions per DD-9); `staging/`, `INGEST/`, `archive/` must share one filesystem for atomic rename (DD-3)
- Local-only LLM inference endpoint (see `INTEGRATIONS.md`) required for Tier-2 classification; workstation-hardware-bounded, no cloud dependency

---

*Stack analysis: 2026-07-10*
