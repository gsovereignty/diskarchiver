# External Integrations

**Analysis Date:** 2026-07-09

## APIs & External Services

**Local LLM inference (Tier-2 classification, NFR-11):**
- OpenAI-compatible endpoint (MLX / LM Studio / llama.cpp / vLLM) — `POST {base_url}/chat/completions`
  - SDK/Client: none — raw stdlib `urllib.request` (`src/diskarchiver/llm/adapters/openai_compat.py`)
  - Auth: none (loopback-only, no API key); config key `[llm] base_url` (e.g. `http://localhost:8080/v1` in `diskarchiver.toml`)
  - Structured output via `response_format: json_schema` derived from the single FR-C4 schema (`src/diskarchiver/llm/schema.py`)
  - Currently configured (local operational file `diskarchiver.toml`) against an MLX server on `127.0.0.1:8080` serving `mlx-community/Qwen2.5-14B-Instruct-4bit`, context window 32768
- Native Ollama — `POST {base_url}/api/chat` (fallback runtime, D3-03)
  - SDK/Client: none — raw stdlib `urllib.request` (`src/diskarchiver/llm/adapters/ollama_native.py`)
  - Auth: none (loopback-only); config key `[llm] base_url` (default `http://localhost:11434`)
  - Structured output via native `format:` JSON-schema field
  - Deferred/not yet exercised in this workspace (per user memory: "Phase 3 Ollama deferred")
- Mock provider for deterministic testing: `src/diskarchiver/llm/adapters/mock.py` (no network)

**Hard local-only guard (DD-12/V9):** `src/diskarchiver/llm/__init__.py` (`get_provider`) and each adapter's own `_require_local()` reject any configured host that is not `localhost` / `127.0.0.1` / `::1` — no cloud LLM endpoint can ever be selected, even via misconfiguration. Provider selection is entirely config-driven (`config.llm['provider']` ∈ `mock` | `openai_compat` | `ollama`), never an `if model == ...` code branch.

**External CLI binaries invoked as local integrations (not network calls):**
- `exiftool` (via `pyexiftool`'s `ExifToolHelper`, one long-lived `-stay_open` process) — metadata/EXIF extraction (`src/diskarchiver/scan/signals.py`, `src/diskarchiver/scan/pipeline.py`) and embedded thumbnail extraction (`src/diskarchiver/vision/thumbnails.py`)
- `smartctl` (smartmontools) — SMART drive-health probing via `subprocess.run(["smartctl", "--json", ...])`; absence degrades to an explicit `"unavailable"` health state, never assumed healthy (`src/diskarchiver/platform/macos.py`)
- `sips` (macOS built-in) — raster image thumbnail decode, writes to a destination-side temp file then reads it back (`src/diskarchiver/vision/thumbnails.py`)
- `ffmpeg` — video keyframe extraction for thumbnails, piped to stdout (`src/diskarchiver/vision/thumbnails.py`)

## Data Storage

**Databases:**
- SQLite (stdlib `sqlite3`), WAL journal mode — the sole persistence layer ("catalog"), no ORM, raw SQL only
  - Connection factory: `src/diskarchiver/catalog/db.py` (`connect()` for the single writer, `connect_readonly()` via `file:<path>?mode=ro` URI for readers)
  - PRAGMAs: `journal_mode=WAL`, `synchronous=NORMAL`, `busy_timeout=30000`, `foreign_keys=ON`
  - Single dedicated writer thread (`src/diskarchiver/catalog/writer.py`, `CatalogWriter`); WAL readers never block the writer
  - Schema/migrations: `src/diskarchiver/catalog/migrations.py`
  - Path configured via `catalog_path` in `diskarchiver.toml` (default `catalog.sqlite`); example live catalogs in this workspace: `catalog.sqlite`, `catalog_adata.sqlite` (both gitignored — never committed, per `.gitignore`)
  - Audit-trail JSONL sink written alongside the catalog (`<catalog-stem>.events.jsonl`) as a dual-write with the `events` table (`src/diskarchiver/events.py`) — also gitignored

**File Storage:**
- Local filesystem only. The "archive" is a plain destination directory (no cloud storage, no object store) — `staging/`, `INGEST/`, and `archive/` must share one filesystem so promotion is an atomic rename (DD-3, FR-I8)
- Content-addressable store (CAS) for deduplicated file bytes: `src/diskarchiver/cas/store.py`, `src/diskarchiver/cas/tee.py`, `src/diskarchiver/cas/cleanup.py`

**Caching:**
- None detected

## Authentication & Identity

**Auth Provider:**
- None — single-user local CLI tool, no login/auth system, no user accounts
- "Identity" in this codebase refers to volume/drive identity (serial numbers, volume UUIDs), not user identity: `src/diskarchiver/identity.py`

## Monitoring & Observability

**Error Tracking:**
- None (no Sentry/Bugsnag/etc.) — errors surface as CLI exceptions/exit codes

**Logs:**
- Structured audit-trail events: dual-written to the SQLite `events` table and a JSONL sidecar file (`<catalog>.events.jsonl`) via `src/diskarchiver/events.py`; every mutating operation is required to emit an event (FR-R2/FR-R4) so state changes are always reconstructible
- No external log aggregation service

## CI/CD & Deployment

**Hosting:**
- None — runs as a local CLI on the operator's own workstation (macOS Apple Silicon primary)

**CI Pipeline:**
- No CI configuration detected (no `.github/workflows`, no other CI config found in repo root)

## Environment Configuration

**Required env vars:**
- None detected — configuration is via TOML file (`diskarchiver.toml`) and CLI flags, not environment variables

**Secrets location:**
- No secrets management observed. `diskarchiver.toml` (gitignored) holds the only "sensitive" runtime detail, a local-only LLM endpoint URL — never a credential, since all endpoints are loopback-only and unauthenticated by design

## Webhooks & Callbacks

**Incoming:**
- None

**Outgoing:**
- None (all LLM calls are synchronous request/response over loopback HTTP, not webhook-style callbacks)

## Optional External System (not a code dependency)

**Immich (photo browsing/curation, SPEC §13, DD-8):**
- Referenced extensively in `SPEC.md` as an optional, user-operated external system for photo browsing, near-duplicate review, and faces/places metadata
- Not invoked or integrated by any code in `src/diskarchiver` — it is a downstream consumer of the archive tree (`archive/memories`), never mutated by diskarchiver, and diskarchiver never talks to Immich's API or database
- If adopted, the user runs Immich separately (Docker-capable host); its Postgres DB is expected to be dumped nightly into the archive's `_meta/` directory by the user's own process, not by this codebase

---

*Integration audit: 2026-07-09*
