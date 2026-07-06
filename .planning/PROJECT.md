# diskarchiver

## What This Is

A single-user CLI tool (Python 3.13) that consolidates ~50 accumulated USB sticks, external
drives, and optical discs — most of them offline at any moment, heavily cross-duplicated —
into one organized, human-browsable archive on a user-designated destination directory, with
machine-checkable proof that every source file is either archived-and-verified or explicitly
excluded, so drives can be confidently retired. After the drive campaign it becomes a *living
archive*: a `watch` service continuously processes files dropped into an `INGEST/` directory.
Classification is assisted by a **local-only** LLM (no cloud, ever). The full contract lives in
`SPEC.md`; open questions are desk-researched in `research/`.

## Core Value

**Completeness with proof (G1):** no source drive is retired without a machine-checkable
proof that every file on it is hash-verified in the archive or covered by a reviewed exclusion.
Everything else — dedup, classification quality, browsability — serves this. The tool proposes;
the human disposes; nothing on a source drive is ever modified (G5, NG4).

## Requirements

### Validated

<!-- Shipped and confirmed valuable. -->

- [x] Register/attach drives with mandatory human identification + SMART/read-error health monitoring (FR-D*) — **Validated in Phase 1: Walking Skeleton (M0)**. Real-hardware SMART-prefail confirmation on a physically failing drive (FR-D5) is fixture-proven and awaits hardware sign-off (tracked in `01-HUMAN-UAT.md`).
- [x] Resumable, read-only scan: BLAKE3-256 hash + metadata/EXIF extraction into a SQLite catalog (FR-S*) — **Validated in Phase 1: Walking Skeleton (M0)**. Crash-safe kill-9 resume, durable per-file/per-directory read-error records (G1 completeness), and no-source-write guarantee all verified.
- [x] Status/reporting/event-log UX (FR-R*) — **Validated in Phase 1: Walking Skeleton (M0)**. Fleet status view + JSONL/catalog `events` audit trail verified.

Awaiting real-hardware confirmation (code complete, tracked in `01-HUMAN-UAT.md`): two-drive concurrent ≥250 MB/s sustained throughput (NFR-3). See `.planning/REQUIREMENTS.md` for the full v1 set.

### Active

<!-- Current scope. The authoritative, itemized list with stable IDs is REQUIREMENTS.md.
     These are the top-level capability hypotheses. -->

- [ ] Cross-drive exact-content deduplication + provenance/novelty queries (FR-Q*)
- [ ] Two-tier (rules + local LLM), two-stage (disposition → placement) classification (FR-C*)
- [ ] Content-addressed staging (CAS) + single-session disposition-gated ingest (FR-I*)
- [ ] Reviewed plan → rename-materialized archive with metadata restoration (FR-P*)
- [ ] Archive re-verification + per-drive retirement proofs (FR-V*)
- [ ] Photo pipeline: date-organized memories, companion pairing, optional Immich (FR-F*)
- [ ] INGEST watcher for continuous ongoing ingest (FR-W*)
- [ ] Destination-agnostic + cross-OS (macOS primary, Linux/Windows capable) via platform adapter (NFR-10/11/12/13)

### Out of Scope

<!-- Explicit boundaries with reasoning (from SPEC §4 Non-goals). -->

- Multi-user / server / GUI product polish — CLI + generated HTML reports suffice (NG1)
- Byte-perfect forensic drive imaging (NG2)
- Perceptual/near-duplicate dedup as a *blocking* feature — exact-content dedup only in v1;
  near-dup handling delegated to Immich (NG3, OR-1)
- Automated deletion of anything, anywhere — the tool never deletes source or archive content (NG4)
- Offsite backup / encryption / redundancy — the tool's job ends at a verified local archive (NG5)
- Failing-drive *rescue*/imaging (ddrescue etc.) — detect and halt only (NG6)
- Filesystem drivers — if the host OS can't mount it, the tool doesn't see it (NG7)
- Cloud LLM adapters — Tier-2 is local-only by design (DD-12, A3)
- Recursive hashing *inside* containers in v1 — containers ingested whole (OR-3)

## Context

- **Origin:** ~50 USB sticks, external HDDs, and DVD/CDs accumulated over a decade holding
  family photos, documents, media, and project files, duplicated many times under different
  paths. Drives cannot all be attached at once; the drive carousel is the scarce, tedious
  resource, so each drive should be single-touch (G2) and multiple drives processed
  concurrently (G7).
- **Prior research (`RESEARCH.md`):** no maintained off-the-shelf tool covers index → dedup →
  classify → consolidate end-to-end. git-annex and NeoFinder cover stages 1–2; nothing covers
  the LLM classification stage. Chosen approach: a thin custom SQLite-catalog + local-LLM tool,
  optionally composed with Immich for photo browsing.
- **Open questions desk-researched (`research/`):** every SPEC §18 open item (OR-1..OR-9) plus
  undecided thresholds/config-seeds/LLM-design/platform-adapter/perf/data-model items (B1–B7)
  has a research brief with a *Researched* verdict and a narrowed *Still open* note gated to a
  milestone. Real-corpus/fixture/hardware validation is what remains — notably the **M2 gate**
  (OR-6: local model selection + NFR-7 throughput ceiling).
- **Config seeds present:** `config/{categories,junk,bundles}.yaml` + `config/taxonomy.md`
  already authored; `config/sensitive.yaml` is authorable-now per OR-7 (unblocks M1).
- **Users:** technical, CLI-comfortable owner; secondary consumers are family members browsing
  the finished archive and a future-decades reader who must read it with no custom tooling (G3, NFR-6).

## Constraints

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

## Key Decisions

<!-- Foundational decisions from SPEC §7.1 (DD-*) that constrain future work. -->

| Decision | Rationale | Outcome |
|----------|-----------|---------|
| SQLite catalog as single source of truth (DD-1) | One transactional file; ideal SQL + LLM query surface; trivially snapshot-backed | — Pending |
| Single-session, disposition-gated ingest (DD-2) | Hash everything, stage only keep-objects; single drive touch (G2) | — Pending |
| Content-addressed staging; materialize by rename (DD-3) | Content crosses the bus to destination exactly once; no links ever (2045 readability, G-17) | — Pending |
| Hash = BLAKE3-256 (DD-4) | Fast, cryptographic, parallel, GIL-releasing; wheels on all 3 OSes | — Pending |
| Copy-never-move; sources read-only (DD-5) | Source immutability is the safety guarantee (G5, NFR-1) | — Pending |
| Two-tier, two-stage classification (DD-6) | Rules classify the bulk free; LLM only for ambiguous unique objects; disposition vs placement | — Pending |
| Plans are data, not side effects (DD-7) | Proposed→approved rows; `apply` idempotent/resumable; reviewable + reversible | — Pending |
| Destination filesystem agnosticism (DD-9) | Interchangeable destination; integrity by tool-level hashing + mandatory re-verify sweeps | — Pending |
| Multi-volume parallelism (DD-10) | N attached volumes = N concurrent pipelines; recovers weeks of elapsed time (G7) | — Pending |
| Platform abstraction (DD-11) | All OS-specifics behind one interface; pure-portable core (NFR-12) | — Pending |
| Local LLM only (DD-12) | No content/metadata/telemetry leaves the workstation (A3) | — Pending |

## Evolution

This document evolves at phase transitions and milestone boundaries.

**After each phase transition** (via `/gsd-transition`):
1. Requirements invalidated? → Move to Out of Scope with reason
2. Requirements validated? → Move to Validated with phase reference
3. New requirements emerged? → Add to Active
4. Decisions to log? → Add to Key Decisions
5. "What This Is" still accurate? → Update if drifted

**After each milestone** (via `/gsd-complete-milestone`):
1. Full review of all sections
2. Core Value check — still the right priority?
3. Audit Out of Scope — reasons still valid?
4. Update Context with current state

---
*Last updated: 2026-07-06 after Phase 1 (Walking Skeleton, M0) completion — read-only resumable BLAKE3 scan with human drive identification, health monitoring, and status shipped and verified.*
