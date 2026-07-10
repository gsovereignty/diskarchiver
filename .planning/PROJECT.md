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

None — all prior validations were VOIDED by the 2026-07-10 verification reset (quick 260710-k1r); see Active.

### Active

<!-- Current scope. The authoritative, itemized list with stable IDs is REQUIREMENTS.md.
     These are the top-level capability hypotheses. -->

- [ ] Register/attach drives + SMART/read-error health monitoring (FR-D*) — code built
  (Phase 1) but UNVERIFIED; verification void 2026-07-10. (L1)
- [ ] Resumable read-only BLAKE3 scan + metadata/EXIF into SQLite catalog (FR-S*) — code
  built (Phase 1), UNVERIFIED (only scan exercised; catalog contents never validated →
  seeded new L2 Catalogue). (L1/L2)
- [ ] Status/reporting/event-log UX (FR-R*) — code built (Phase 1), UNVERIFIED. (L1)
- [ ] Structural-unit lock-in: trees that must retain complete internal structure (codebases,
  bundles, TM sets, companion micro-units) detected, human-locked, never split by
  selection/dedup/materialization (FR-U1 — net-new, added 2026-07-10) (L3)
- [ ] Cross-drive exact-content deduplication + provenance/novelty queries (FR-Q*) — unit-aware
- [ ] Two-tier (rules + local LLM), two-stage (selection → placement) classification (FR-C*)
- [ ] Content-addressed staging (CAS) + single-session selection-gated ingest (FR-I*)
- [ ] Reviewed plan → rename-materialized archive with metadata restoration (FR-P*)
- [ ] Archive re-verification + per-drive retirement proofs (FR-V*)
- [ ] INGEST watcher for continuous ongoing ingest (FR-W*)
- [ ] Destination-agnostic + cross-OS (macOS primary, Linux/Windows capable) via platform adapter (NFR-10/11/12/13)
- [ ] *(Stretch, moved 2026-07-10)* Photo pipeline: date-organized memories reorganization,
  optional Immich (FR-F1/F3/F4/F5) (L13) — FR-F2 companion pairing folded into FR-U1 micro-units (L3)
  and stays on the critical path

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
| Pipeline-stage layered roadmap (2026-07-10, quick 260710-rpl) | Supersedes "Vertical MVP / walking skeleton" mode: 12 layers (scan → unit lock-in → select → dedup → ingest → classify-rules → classify-LLM → plan → materialize → verify/retire → watch → photos-stretch), each gated on corpus-wide stage completion; ~~matches actual execution order (M2 ran before M1)~~ **[corrected 2026-07-10 k1r: FALSE — Phase 2 (M1) executed & verified 2026-07-07, BEFORE Phase 3 (M2); the layer order follows data dependencies, not execution order]** and makes the classify re-run dependency explicit | Adopted [superseded 2026-07-10 k1r: Catalogue inserted as L2 → 13 layers; see reset row] |
| Structural units human-locked before select/dedup (FR-U1, 2026-07-10) | Trees like codebases must never be deduped/placed apart even when members duplicate content elsewhere; nesting rule: outermost lock wins; companion groups (FR-F2) are micro-units of the same machinery | Adopted |
| Verification reset (2026-07-10, quick 260710-k1r) | All prior completion claims were unverified or void; restarting verification from scratch under corpus-wide layer gates de-risks G1 completeness-with-proof | Adopted — all layers/requirements reset to Pending; **Catalogue promoted to its own layer (L2)** → clean 13-layer renumber (L1 Scan → L2 Catalogue → … → L13 Photos) |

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
*Last updated: 2026-07-10 — verification reset (quick 260710-k1r): all prior completion/verification claims voided and Catalogue promoted to its own layer L2 → clean 13-layer renumber (L1 Scan → L2 Catalogue → … → L13 Photos); all layers/requirements reset to Pending. Previous: 2026-07-10 — roadmap restructured to pipeline-stage layers (quick 260710-rpl); 2026-07-06 after Phase 1 (Walking Skeleton, M0).*
