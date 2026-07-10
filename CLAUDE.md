<!-- GSD:project-start source:PROJECT.md -->

## Project

**diskarchiver**

A single-user CLI tool (Python 3.13) that consolidates ~50 accumulated USB sticks, external
drives, and optical discs — most of them offline at any moment, heavily cross-duplicated —
into one organized, human-browsable archive on a user-designated destination directory, with
machine-checkable proof that every source file is either archived-and-verified or explicitly
excluded, so drives can be confidently retired. After the drive campaign it becomes a *living
archive*: a `watch` service continuously processes files dropped into an `INGEST/` directory.
Classification is assisted by a **local-only** LLM (no cloud, ever). The full contract lives in
`SPEC.md`; open questions are desk-researched in `research/`.

**Core Value:** **Completeness with proof (G1):** no source drive is retired without a machine-checkable
proof that every file on it is hash-verified in the archive or covered by a reviewed exclusion.
Everything else — dedup, classification quality, browsability — serves this. The tool proposes;
the human disposes; nothing on a source drive is ever modified (G5, NG4).

### Constraints

- **Tech stack**: Python 3.13 (standard build), `blake3`, `exiftool`/PyExifTool, `puremagic`,
  `click`, stdlib `sqlite3` (WAL, raw SQL, no ORM), `watchdog`, smartmontools, `uv` packaging,
  pytest+ruff, `ThreadPoolExecutor` — all decided in SPEC §7.2. External binaries: `exiftool`,
  `smartctl`.

- **Platform**: macOS (Apple Silicon) primary and fully supported in v1; Linux/Windows adapters
  structurally present and CI-tested where possible. All OS-specific behavior behind one
  `Platform` interface (DD-11, NFR-12).

- **Destination**: a plain mounted directory supplied at runtime — no storage hardware, topology,
  or filesystem feature assumed (DD-9, NFR-10). **One structural requirement:** `staging/`,
  `INGEST/`, and `archive/` share one filesystem so materialization is atomic rename, never a
  second copy (DD-3, FR-I8). Integrity carried entirely by tool-level BLAKE3 hashing.

- **LLM**: local inference endpoint only (Ollama / LM Studio / llama.cpp / vLLM, OpenAI-compatible
  on localhost). Classification throughput/quality bounded by workstation hardware; budget is
  wall-clock/compute, not dollars (A3, DD-12, NFR-7).

- **Safety**: no code path writes to a source drive; mounted read-only where the OS allows; all
  destructive-adjacent decisions explicit, reviewed, reversible until physical decommissioning
  (NFR-1, DD-5, G5).

- **Scale envelope**: ≤50 drives, ≤100 TB raw, ≤50 M raw files, ≤20 M unique; design margins 2×.
  Scanning is I/O-bound (USB2 ≈ 30 MB/s); total campaign is weeks of elapsed time; interruption
  tolerated everywhere (NFR-2).
<!-- GSD:project-end -->

<!-- GSD:stack-start source:STACK.md -->

## Technology Stack

Python 3.13, `uv`-managed (`pyproject.toml`). Runtime deps only `blake3`, `click`, `puremagic`,
`pyexiftool`; stdlib `sqlite3` (WAL, single-writer thread) is the sole persistence layer
(`src/diskarchiver/catalog/db.py`). External binaries `exiftool`/`smartctl` via subprocess with
graceful degradation when absent. Two localhost-only LLM adapters (OpenAI-compat `:8080/v1`,
Ollama native `:11434`), both loopback-guarded. `watchdog` is spec'd but not yet a dependency
(L11 watcher unbuilt). No CI, no cloud services, no secrets/env-vars. Full details:
`.planning/codebase/STACK.md`, `.planning/codebase/INTEGRATIONS.md`.
<!-- GSD:stack-end -->

<!-- GSD:conventions-start source:CONVENTIONS.md -->

## Conventions

`snake_case` modules in feature packages (`cas/`, `catalog/`, `classify/`, `selection/`, `dedup/`,
`llm/`, `scan/`, `platform/`, `vision/`, `feedback/`); one CLI verb per module in `commands/`,
wired centrally in `src/diskarchiver/cli.py`. Verb-first function names; `_`-prefixed internals.
pytest + ruff; `@slow` marks live-endpoint ITs (excluded by `-m "not slow"`). **Rename to know:**
`disposition/` → `selection/` (2026-07-09, quick 260709-k2o) — never reintroduce `disposition`
as a module/symbol name; it survives only as three sanctioned byte-literals (stored
`classifications.stage` token, FR-C4 on-wire field, Tier-1 prompt vocab line) kept for FR-C5
idempotency. Full details: `.planning/codebase/CONVENTIONS.md`, `.planning/codebase/TESTING.md`.
<!-- GSD:conventions-end -->

<!-- GSD:architecture-start source:ARCHITECTURE.md -->

## Architecture

Layered CLI: click group (`src/diskarchiver/cli.py`) → one command module per verb
(`src/diskarchiver/commands/*.py`, each exposing `run()` returning `list[str]`) → feature
packages → single-writer WAL SQLite catalog (one dedicated `CatalogWriter` thread). All
OS-specifics behind `src/diskarchiver/platform/base.py` (macOS real; Linux/Windows intentional
`NotImplementedError` stubs). LLM access behind one provider protocol
(`src/diskarchiver/llm/__init__.py::get_provider`, localhost-only, config-selected adapter).
Every mutating operation dual-writes catalog `events` + JSONL inside the transaction. No code
path writes to source drives (NFR-1, statically audited; destination writes carry
`# nfr1-dest-write:` markers). Full details: `.planning/codebase/ARCHITECTURE.md`,
`.planning/codebase/STRUCTURE.md`; known debt/blockers: `.planning/codebase/CONCERNS.md`.
<!-- GSD:architecture-end -->

<!-- GSD:skills-start source:skills/ -->

## Project Skills

No project skills found. Add skills to any of: `.claude/skills/`, `.agents/skills/`, `.cursor/skills/`, `.github/skills/`, or `.codex/skills/` with a `SKILL.md` index file.
<!-- GSD:skills-end -->

<!-- GSD:workflow-start source:GSD defaults -->

## GSD Workflow Enforcement

Before using Edit, Write, or other file-changing tools, start work through a GSD command so planning artifacts and execution context stay in sync.

Use these entry points:

- `/gsd-quick` for small fixes, doc updates, and ad-hoc tasks
- `/gsd-debug` for investigation and bug fixing
- `/gsd-execute-phase` for planned phase work

Do not make direct repo edits outside a GSD workflow unless the user explicitly asks to bypass it.
<!-- GSD:workflow-end -->

<!-- GSD:profile-start -->

## Developer Profile

> Profile not yet configured. Run `/gsd-profile-user` to generate your developer profile.
> This section is managed by `generate-claude-profile` -- do not edit manually.
<!-- GSD:profile-end -->
