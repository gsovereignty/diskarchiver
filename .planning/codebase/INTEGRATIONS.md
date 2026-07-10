# External Integrations

**Analysis Date:** 2026-07-10

## APIs & External Services

**Local LLM inference (Tier-2 classification, NFR-11/DD-12):**
- No cloud LLM service is ever contacted — the provider factory (`src/diskarchiver/llm/__init__.py:get_provider`) fail-closed rejects any configured host that is not `localhost` / `127.0.0.1` / `::1` (`_LOCAL_HOSTS`, `LLMConfigError` raised otherwise). `0.0.0.0` is explicitly excluded as non-loopback.
- Two concrete local adapters, selected purely by config (`[llm].provider`), never by an `if model == ...` branch:
  - **OpenAI-compatible** - `src/diskarchiver/llm/adapters/openai_compat.py`
    - Default endpoint: `http://localhost:8080/v1` (`_DEFAULT_BASE_URL`), POSTs to `<base_url>/chat/completions`
    - Targets local servers such as MLX (`mlx-lm`) or LM Studio / llama.cpp / vLLM exposing an OpenAI-compatible API
    - Live example config in `diskarchiver.toml`: `provider = "openai_compat"`, `base_url = "http://localhost:8080/v1"`, `model = "mlx-community/Qwen2.5-14B-Instruct-4bit"`, `max_context = 32768`
    - Uses stdlib `urllib.request` only (no `requests`/`httpx` dependency) — see `# noqa: S310 - localhost-only, guarded at construction`
  - **Ollama native** - `src/diskarchiver/llm/adapters/ollama_native.py`
    - Default endpoint: `http://localhost:11434` (`_DEFAULT_BASE_URL`), POSTs to `<base_url>/api/chat`
    - Per user memory: this adapter's live end-to-end pairing is deferred ("Phase 3 Ollama deferred" — NFR-11 cross-runtime parity stays open)
  - **Mock provider** (test-only, no network) - `src/diskarchiver/llm/adapters/mock.py` — deterministic fixed verdicts, used by the NFR-11 unit test suite
- Common contract: `src/diskarchiver/llm/protocol.py` defines the `Provider` protocol (`probe`, `classify_batch`, `estimate_run`) and a frozen `Capabilities` dataclass (`vision`, `max_context`, `tokens_per_sec`, `enforces_grammar`) with fail-safe defaults (unproven capability = assume the weaker case)
- Supporting layer modules: `src/diskarchiver/llm/batch.py` (batch packing against `max_context`), `src/diskarchiver/llm/prompt.py` (prompt rendering + content-hashed `prompt_version`), `src/diskarchiver/llm/retry.py` (parse→repair→single→review ladder), `src/diskarchiver/llm/schema.py` / `validate.py` (FR-C4 schema + zero-dependency closed-enum validator), `src/diskarchiver/llm/estimate.py` (FR-C8 wall-clock/token cost projection)

**No other external APIs/SaaS integrations exist.** No payment, email, analytics, or third-party web API calls found anywhere in `src/diskarchiver/`.

## Data Storage

**Databases:**
- SQLite (stdlib `sqlite3`), WAL mode - the sole persistence layer, one catalog file per campaign
  - Connection factory: `src/diskarchiver/catalog/db.py` — `connect()` (single writer, `journal_mode=WAL`, `synchronous=NORMAL`, `busy_timeout=30000`, `foreign_keys=ON`) and `connect_readonly()` (`mode=ro` URI, readers never block the writer)
  - Schema files: `src/diskarchiver/catalog/schema.sql`, `schema_m1.sql`, `schema_dir_decisions.sql`, `schema_scan_exclude.sql`
  - Migrations: `src/diskarchiver/catalog/migrations.py`
  - Single-writer discipline enforced by `src/diskarchiver/catalog/writer.py` (`CatalogWriter`) — all writers funnel through one dedicated thread/connection; no code path opens a second write connection
  - Local example catalogs present in the repo working tree (gitignored, not committed): `catalog.sqlite`, `catalog_adata.sqlite` (per user memory: live 80k-file/523GB example corpus)
  - Path configured via `catalog_path` in `diskarchiver.toml` (e.g. `catalog_path = "catalog_adata.sqlite"`)

**File Storage:**
- Local filesystem only — no cloud storage (S3, GCS, etc.) integration anywhere
- Destination is a user-supplied plain mounted directory (DD-9); no assumed storage hardware/filesystem features
- Content-addressable store (CAS): `src/diskarchiver/cas/store.py`, `src/diskarchiver/cas/tee.py` (streaming tee-hash-and-write, `ThreadPoolExecutor`-based), `src/diskarchiver/cas/cleanup.py`
- Structural constraint: `staging/`, `INGEST/`, and `archive/` must share one filesystem so materialization is an atomic rename, never a second copy (DD-3, FR-I8)

**Caching:**
- None — no Redis/memcached or other cache service

## Authentication & Identity

**Auth Provider:**
- None — single-user local CLI tool, no login/auth system, no user accounts
- "Identity" in this codebase refers to *drive* identity (volume serial/UUID resolution), not user identity: `src/diskarchiver/identity.py`

## Monitoring & Observability

**Error Tracking:**
- None (no Sentry/Bugsnag/etc.)

**Logs:**
- Structured JSONL event log per catalog, written alongside the sqlite file: `src/diskarchiver/events.py` (e.g. `catalog.events.jsonl`, `catalog_adata.events.jsonl` present in working tree, gitignored)
- No external log aggregation service

## CI/CD & Deployment

**Hosting:**
- None — local CLI tool only, not deployed to any server/cloud

**CI Pipeline:**
- None found — no `.github/workflows/`, no other CI config (`.gitlab-ci.yml`, `Jenkinsfile`, etc.) present in the repository

## Environment Configuration

**Required env vars:**
- None detected — configuration is entirely file-based (`diskarchiver.toml` + `config/*.toml` rule packs), no `os.environ` reads for secrets or service endpoints found in `src/diskarchiver/`

**Secrets location:**
- Not applicable — no secrets/API keys are used anywhere in this codebase (local-only LLM over loopback HTTP, local SQLite, local filesystem). `config/sensitive.toml` defines rules for *detecting* secrets/wallets in scanned source data — that is a scanning feature, not the tool's own credential storage.

## Webhooks & Callbacks

**Incoming:**
- None. The planned `watch` service (SPEC §8.10, "living archive" `INGEST/` monitor) will use filesystem-event watching (`watchdog`, per SPEC/CLAUDE.md), not HTTP webhooks — and per `STACK.md` this dependency/module is not yet implemented (no `watchdog` import found in `src/diskarchiver/`)

**Outgoing:**
- None — the only outbound network calls are the loopback HTTP requests to the local LLM endpoint described above (`src/diskarchiver/llm/adapters/openai_compat.py`, `ollama_native.py`), both guarded to reject non-loopback hosts

---

*Integration audit: 2026-07-10*
