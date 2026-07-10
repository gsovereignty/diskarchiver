# Roadmap: diskarchiver

## Overview

diskarchiver consolidates ~50 accumulated, mostly-offline, heavily-duplicated USB sticks and
drives into one organized, human-browsable archive — with machine-checkable proof that every
source file is either hash-verified in the archive or explicitly reviewed-out before a drive is
retired (G1).

**Mode: Pipeline-stage layers** (restructured 2026-07-10, quick task 260710-rpl — supersedes
the original "Vertical MVP / walking skeleton" mode). Each layer is one stage of the data
pipeline, built and run to completion **across the whole corpus** before the next stage begins.
A layer's gate is *corpus-wide stage completion with stable output*, not a demonstrable
end-to-end milestone. The layer order follows the data dependencies:

```
L1 scan → L2 lock units → L3 select → L4 dedup → L5 ingest(CAS) → L6 classify-rules
   → L7 classify-LLM → L8 plan → L9 materialize → L10 verify/retire → L11 watch
   → L12 photos (stretch)
```

SPEC §15 milestones map onto layers as: M0→L1 · M1→L3/L4/L5 · M2→L6/L7 · M3→L8/L9 ·
M4→L12 (stretch) · M5→L10 · M6→L11. L2 (Unit lock-in) is net-new scope (FR-U1).
G1 "retire a drive with proof" first exists at L10 — accepted trade-off for a single-user
campaign; the FR-C8 estimator / NFR-7 projection / pilot mechanisms remain as intra-layer
gates against wasted full-corpus compute, and a canary-drive smoke pass may be run through
all layers before committing any expensive full-corpus run.

**History note:** L1 was completed as Phase 1 (M0) and L6/L7 were completed (provisionally)
as Phase 3 (M2) under the previous structure. Completed work is preserved as-is, not
re-opened. L6/L7 ran against the raw catalog *before* L2–L5 existed and are marked
**provisional — re-run against L5's CAS keep-set** once L2–L5 land.

## Layers

**Layer Numbering:**

- Integer layers (1, 2, 3): planned pipeline stages
- Decimal layers (2.1, 2.2): urgent insertions (marked with INSERTED)

Decimal layers appear between their surrounding integers in numeric order.

- [x] **L1: Scan + Catalog** *(was Phase 1 / M0)* - Read-only resumable scan + BLAKE3 catalog with mandatory human drive identification, health monitoring, and status (11 plans; verified 13/14 must-haves, 2 hardware-gated items tracked in 01-HUMAN-UAT.md) (completed 2026-07-06)
- [ ] **L2: Unit lock-in** *(NEW scope, FR-U1)* - Structural-unit detection (codebases, bundles, containers, TM trees, companion micro-units) + human lock gate; locked units are never split downstream
- [ ] **L3: Select** *(M1 part)* - keep/skip verdict for every catalogued object, unit keep-dominance, sensitive/TM forced-keep, junk filter; scan-kind vocab reconciliation + metadata/EXIF pass
- [ ] **L4: Dedup** *(M1 part)* - Unit-aware unique-object analysis + cross-drive novelty/dupes reporting
- [ ] **L5: Ingest / CAS** *(M1 part)* - Copy the unique keep-set into content-addressed storage with write-path verification
- [ ] **L6: Classify — algorithmic** *(was Phase 3 / M2 part)* - Tier-1 deterministic placement rules + taxonomy (**Done, provisional** — 0%-coverage kind-vocab blocker; re-run against L5 keep-set)
- [ ] **L7: Classify — LLM** *(was Phase 3 / M2 part)* - Tier-2 local-only LLM remainder (**Done, provisional** — live dry-run proven 300/300; label-free gate run + NFR-11 parity pending; re-run against L5 keep-set)
- [ ] **L8: Plan** *(M3 part)* - Compile approved classifications into a reviewed, diffable, human-approved move-plan
- [ ] **L9: Materialize** *(M3 part)* - Verified, metadata-preserving, tool-independent archive materialized by atomic rename; locked units placed intact
- [ ] **L10: Verify + Retire** *(M5)* - Machine-checkable per-drive verification proofs and drive retirement with certificates
- [ ] **L11: Living Archive** *(M6)* - Continuous crash-safe INGEST watcher, scheduled integrity sweeps, cross-OS CI
- [ ] **L12: Photos** *(M4 — STRETCH)* - Date-organized memories reorganization (in-archive migration, no re-staging); optional Immich library

## Layer Details

### L1: Scan + Catalog *(was Phase 1: Walking Skeleton / M0)*

**Goal**: Scan real drives read-only into a resumable BLAKE3 catalog, gated by mandatory human drive identification and drive-health monitoring, with a global status view.
**Depends on**: Nothing (first layer)
**Requirements**: FR-D1, FR-D2, FR-D3, FR-D3a, FR-D5, FR-S1, FR-S2, FR-S3, FR-S4, FR-S5, FR-R1, FR-R2, NFR-1, NFR-2, NFR-3
**Optional/stretch**: NFR-9 (unattended-session sleep-inhibit + completion notify)
**Success Criteria** (what must be TRUE):

  1. User can `register` then `attach` a real volume (FAT32/exFAT/APFS/DVD), confirming or correcting a proposed match; `scan` refuses to run without a current user-confirmed attachment binding, and identity contradictions block until resolved (FR-D1/D2/D3/D3a).
  2. `scan` walks a drive read-only, computes BLAKE3-256 for every regular file, records path/size/mtime/birthtime + light content signals, logs per-file read errors without aborting, and no code path writes to the source (FR-S1/S2/S4/S5, NFR-1).
  3. A `scan` killed with kill -9 at any point resumes without rework or duplicate rows (FR-S3, NFR-2).
  4. Two real drives scan concurrently sustaining sequential read speed (≥250 MB/s USB3 SSD); a SMART fault at attach or a read-error storm halts reads and flags the device `suspect`, resumable only via explicit `--accept-risk` (FR-D5, NFR-3).
  5. `status` shows drives by lifecycle stage, byte counts, and health flags; every mutating operation is JSONL-logged and recorded in the catalog `events` table (FR-R1/R2).

**Plans**: 11 plans (7 original + 3 gap-closure from verification + 1 review gap-closure)
**Wave 1**

- [x] 01-01-PLAN.md — Skeleton A: uv scaffold + CLI group (--config) + WAL SQLite catalog (single-writer, §10, binding + free-space columns) + Platform adapter (identity incl free space)

**Wave 2** *(blocked on Wave 1 completion)*

- [x] 01-02-PLAN.md — Skeleton B: thin scan pipeline + wired register/attach/scan/status (slug override, free space, persisted binding, --config) → real BLAKE3 hash, e2e GREEN

**Wave 3** *(blocked on Wave 2 completion)*

- [x] 01-03-PLAN.md — Identity gate: mandatory human attach (confirm/correct/new) + physical description + persisted binding resolved by scan + contradiction blocking (FR-D1/D3/D3a)

**Wave 4** *(blocked on Wave 3 completion)*

- [x] 01-04-PLAN.md — Drive health: SMART tri-state at attach + two-profile read-error/latency monitor + suspect halt + session-scoped --accept-risk waiver (FR-D5)

**Wave 5** *(blocked on Wave 4 completion)*

- [x] 01-05-PLAN.md — Walk fidelity + inline content signals: NFC+raw path/flags/birthtime + MIME/EXIF/encoding (FR-S1/S5)

**Wave 6** *(blocked on Wave 5 completion)*

- [x] 01-06-PLAN.md — Resumable scan: kill-9 resume + read-error capture + NFR-1 no-source-write audit + caffeinate wrap (FR-S3/S4, NFR-1/2/9)

**Wave 7** *(blocked on Wave 6 completion)*

- [x] 01-07-PLAN.md — Status dashboard + FR-R2 JSONL/events audit trail + NFR-3 concurrent-drive throughput benchmark (FR-R1/R2, NFR-3)

#### Gap Closure *(verification found 3 blocker/partial gaps; plans 01-08..01-10)*

**Gap-Closure Wave 1** *(01-08 and 01-10 touch disjoint files — run concurrently)*

- [x] 01-08-PLAN.md — Gap #1: walk-time `stat()` failure recorded as a durable files.error row and never aborts the scan; poison file becomes a resume-skip member; escaping exception leaves scans row resumable (FR-S4, FR-S1, NFR-2)
- [x] 01-10-PLAN.md — Gap #3: resolve the backing `/dev` device node before SMART probe so a real prefail is observable on macOS; end-to-end prefail gate flags suspect + blocks scan without --accept-risk (FR-D5)

**Gap-Closure Wave 2** *(01-09 shares commands/scan.py with 01-08 — blocked on 01-08)*

- [x] 01-09-PLAN.md — Gap #2: fail-fast CatalogWriter (observable thread death, timeout-based submit, non-blocking close) + scan-command failure surfaced as ClickException with scans row left resumable — no silent row loss, no indefinite hang (NFR-2)

#### Review Gap Closure *(01-REVIEW.md WR-02/WR-03 — developer elected to close before phase done)*

**Review Gap-Closure Wave 1**

- [x] 01-11-PLAN.md — WR-02: scans.errors/files_seen derived from committed truth so a resumed generation's reported tally matches the files table (G1 proof); WR-03: an unreadable directory (scandir EACCES / dir-stat failure) recorded as a durable files.error row instead of silently vanishing, closing the file-vs-directory FR-S4 asymmetry (FR-S4, FR-S1, FR-R1, NFR-2)

### L2: Unit lock-in *(NEW)*

**Goal**: Identify every directory tree that must retain its complete internal structure — codebases, macOS bundles, containers, Time Machine sets, companion-file micro-units — propose them ranked, and have the human **lock** them before any downstream stage can split them.
**Depends on**: L1
**Requirements**: FR-U1 (new), FR-S7, FR-S8, FR-S12, FR-F2 (as companion micro-units)
**Semantics** ("never deduped apart" = four guarantees; storage is NOT one of them):

  - Storage unchanged: CAS stores one blob per hash regardless.
  - Selection (L3): a file inside a kept unit cannot be skipped because its content exists elsewhere — the unit's keep verdict dominates (extends Q-20 keep-dominance to all locked units).
  - Dedup accounting (L4): unit-internal files count as part of the unit, not free-floating dupes; whole-unit duplication still detected via `tree_hash`.
  - Placement (L8/L9): the unit's full internal tree is reproduced at its archive location; duplicate content needed both inside a unit and standalone is placed twice — first by atomic rename, subsequent by re-hashed copy (the existing FR-P4 mechanism).

**Success Criteria** (what must be TRUE):

  1. Unit detection has run over the entire catalog: VCS roots (.git/.hg/.svn), package manifests, macOS bundles, Time Machine trees, disk-image contents, and FR-F2 companion groups (RAW+JPEG, video+THM, HEIC+MOV, XMP/AAE) as micro-units.
  2. High-confidence classes (VCS roots, bundles, TM) auto-lock by rule; ambiguous trees go to a ranked human review list with bulk approve — every auto-lock rule's output and every human decision is recorded (G5: tool proposes, human disposes).
  3. Nesting rule enforced: **outermost lock wins** for placement; inner units are recorded but travel with their parent (decided 2026-07-10).
  4. Locks recorded in the catalog (`tree_instances`, keyed by `tree_hash`) — re-runnable and auditable; a re-run proposes no new un-reviewed candidates.
  5. No downstream stage (L3 select, L4 dedup, L8/L9 plan/materialize) can split a locked unit.

**Plans**: TBD

### L3: Select *(M1 part)*

**Goal**: Decide keep/skip for every catalogued object — catalog-only, cheap, honoring unit keep-dominance — and complete the enrichment pass that unblocks L6's re-run.
**Depends on**: L2
**Requirements**: FR-C9, FR-S6, FR-S11, FR-D4, FR-R4
**Success Criteria** (what must be TRUE):

  1. Tier-1 selection assigns `keep`/`skip:<reason>` to every catalogued object; junk auto-skips (FR-S6); sensitive material (wallets/keys/seed phrases) always forces `keep` and dominates skip (FR-S11); Time Machine trees and all locked units honor keep-dominance (FR-C9, L2 semantics).
  2. Scan-kind vocabulary reconciled with the Tier-1 rule-pack + metadata/EXIF enrichment pass done — so L6's re-run can hit its ≥80% coverage target and L12 has EXIF dates available (the top M2 blocker, and the EXIF carve-out for photos-as-stretch).
  3. Lifecycle transitions (`registered→scanned→…`) timestamped in the event log (FR-D4, FR-R4).
  4. Selection is re-runnable and stable: a re-run over an unchanged catalog produces identical verdicts.

**Plans**: TBD

### L4: Dedup *(M1 part)*

**Goal**: Compute the unit-aware unique-object set and cross-drive novelty/duplication reports over the whole corpus.
**Depends on**: L3
**Requirements**: FR-Q1, FR-Q2, FR-Q3, FR-S9, NFR-4
**Success Criteria** (what must be TRUE):

  1. Unique objects and their full location sets are first-class queryable (FR-Q1); `dupes` reports duplicate factor overall and per-drive, largest groups, and per-drive novelty on a 10-drive corpus in <30 s (FR-Q2, NFR-4); same-content/same-name reports available (FR-Q3).
  2. Dedup accounting is unit-aware: unit-internal files are counted as part of their unit, never reported as free-floating duplicates; whole-unit duplicates detected via `tree_hash`; no locked unit split.
  3. Per-scan completion summary reports files, bytes, errors, novelty %, throughput (FR-S9).
  4. Reports are stable across a re-run on an unchanged catalog.

**Plans**: TBD

### L5: Ingest / CAS *(M1 part)*

**Goal**: Copy exactly the unique keep-set into content-addressed storage with write-path verification — the corpus's one expensive bus-crossing.
**Depends on**: L4
**Requirements**: FR-I1, FR-I2, FR-I3, FR-I4, FR-I5, FR-I6, FR-I7, FR-I8, NFR-5, NFR-10, NFR-13
**Success Criteria** (what must be TRUE):

  1. `preflight-dest` validates the NFR-10 destination capability set including cross-directory atomic rename between `staging/`/`INGEST/`/`archive/`; `ingest`/`apply` refuse when the rename probe fails (FR-I7/I8, NFR-10).
  2. `ingest <slug>` copies exactly the keep set to the CAS, fsyncs, and re-hashes from the destination before marking `staged`; skip objects are catalogued but never staged; an interrupted copy is restarted and a partial object is never recorded as staged; `ingest --pending` completes deferred copies on re-attach (FR-I1/I2/I3/I4/I5).
  3. ≥3 drives scan+select+stage concurrently with near-linear scaling (≤1.3× slowest drive) (NFR-13).
  4. A nightly `catalog.sqlite` snapshot lands on the destination and the WAL catalog survives a crash with ≤1 day re-scan cost (FR-I6, NFR-5).

**Plans**: TBD

### L6: Classify — algorithmic *(was Phase 3 / M2, Tier-1 half)*

**Goal**: Tier-1 deterministic placement rules + versioned taxonomy cover ≥80% of the unique keep-set, re-runnable and fully audited.
**Depends on**: L5 (for the honest corpus-wide run; code already built)
**Requirements**: FR-C1, FR-C2, FR-Q4
**Status**: **Done, provisional** — code-complete and verified as part of Phase 3, but executed against the raw catalog before L2–L5 existed. Blocked at 0% real coverage by the scan-kind/rule-pack vocabulary mismatch (fixed in L3's gate). **Re-run against L5's keep-set required.**
**Success Criteria** (what must be TRUE):

  1. A user-editable versioned taxonomy defines archive structure; Tier-1 deterministic placement rules cover ≥80% of the unique keep-set, are re-runnable and auditable, and every hit records its `rule_id` (FR-C1/C2).
  2. Locked units are classified as single objects (tree verdicts), never member-by-member.
  3. Path-provenance aggregation per object (ranked directory names) is available as a classification input signal (FR-Q4).

### L7: Classify — LLM *(was Phase 3 / M2, Tier-2 half)*

**Goal**: Classify the post-L6 remainder via a local-only LLM within the NFR-7 compute ceiling, with full per-classification auditability.
**Depends on**: L6
**Requirements**: FR-C3, FR-C4, FR-C5, FR-C7, NFR-7, NFR-11
**Optional/stretch**: FR-C8 (run estimator + hard caps; effectively required to enforce NFR-7), FR-S10 (thumbnail sidecars), FR-C6 (vision-assisted image classification), FR-Q5 (catalog subset export)
**Status**: **Done, provisional** — live dry-run proven (300/300 placed against real MLX); the label-free M2 gate run (NFR-7 projection) and NFR-11 two-adapter parity are pending a manual runtime install, and content excerpts need L5's CAS. **Re-run against L5's keep-set required.**
**Success Criteria** (what must be TRUE):

  1. Tier-2 local-LLM classification handles the post-L6 remainder in batches over a pluggable local-only provider (OpenAI-compatible + native Ollama); structured per-stage outputs carry confidence, below-threshold routes to a review queue, and low-confidence selections default to `keep` never a silent skip (FR-C3/C4, NFR-11).
  2. Every classification records tier, `rule_id | model+prompt_version`, `input_digest`, and timestamp (FR-C5).
  3. The label-free gate passes: NFR-7 projection within the ~2-week ceiling + FR-C2 coverage + taxonomy-fit + structural zero-unreviewed-skip + rule-agreement on the decidable selection subset; manual corrections compile into few-shot examples / new rules (FR-C7).

#### Classification plan history *(executed as unified Phase 3 before the relayer; spans L6+L7)*

- [x] 03-01-PLAN.md — Groundwork: categories.yaml→toml (zero-dep loader) + synthetic M1-catalog test fixture
- [x] 03-02-PLAN.md — Tier-1 placement engine (FR-C2) + FR-Q4 path-provenance
- [x] 03-04-PLAN.md — llm/ provider layer core (NFR-11 protocol + mock, FR-C4 schema→GBNF/JSON-schema, prompt_version, retry ladder)
- [x] 03-03-PLAN.md — `classify --tier1` + ≥80% coverage harness + D3-12 taxonomy second-level finalization (FR-C1/C2)
- [x] 03-05-PLAN.md — Tier-2 orchestration: D3-04 upstream filter + Q-18 batch packer + Q-20 tree-verdict keep-dominance + `classify --tier2` (FR-C3/C4/C5)
- [x] 03-06-PLAN.md — FR-C8 estimator + hard caps + real localhost-only OpenAI-compat + Ollama adapters (NFR-7 live validation + NFR-11 parity live-proof DEFERRED pending manual install)
- [x] 03-07-PLAN.md — 1k-object pilot + FR-C7 correction miner (rebuilt label-free by quick 260709-n2p)
- [x] 03-08-PLAN.md — Vision slice: FR-S10 thumbnails + FR-C6 vision classify (de-scopable)
- [x] 03-09-PLAN.md — FR-Q5 `export` catalog subsets JSON/CSV + parquet behind optional dep

### L8: Plan *(M3 part)*

**Goal**: Compile approved classifications into a concrete, deterministic, human-reviewable move-plan — the G5 boundary: this layer proposes, the human disposes, L9 executes.
**Depends on**: L7
**Requirements**: FR-P1, FR-P2, FR-P6
**Success Criteria** (what must be TRUE):

  1. `plan` compiles approved classifications into a concrete move-plan with deterministic collision resolution and produces HTML/markdown per-category review artifacts + a diffable plan file, approvable whole-category / subtree / per-item (FR-P1/P2).
  2. Locked units are planned as intact subtrees — a unit appears in the plan as one reviewable entry, never as splittable members.
  3. A taxonomy change regenerates an in-archive migration plan rather than re-staging (FR-P6).
  4. Every classified object appears in a compiled plan (corpus-wide completeness).

**Plans**: TBD

### L9: Materialize *(M3 part)*

**Goal**: Materialize the approved plan into a verified, metadata-preserving, tool-independent archive tree by atomic rename — reading only CAS and catalog.
**Depends on**: L8
**Requirements**: FR-P3, FR-P4, FR-P5, FR-P7, FR-V1, FR-V2, FR-C10, FR-D7, NFR-6
**Success Criteria** (what must be TRUE):

  1. `apply` materializes first placements by atomic same-device rename and subsequent placements by re-hashed copy, is idempotent and resumable (a partial failure leaves the catalog accurate), and reads no source drive (FR-P3/P4/P5).
  2. Locked units' internal trees are reproduced intact at their archive locations; duplicate content appearing both inside a unit and standalone is handled by FR-P4 re-hashed second placements.
  3. Every archived file is hash-verified (staged re-hash inherited by renames, copies re-hashed) and `verify-archive` runs a full re-hash sweep matching the catalog as the precondition for retirement/cleanup (FR-V1/V2).
  4. File metadata is restored on the destination (mtime = best-known original, birthtime = earliest across sightings) and remains authoritative in the catalog/`_meta`; Time Machine sets fold losslessly into `latest/` + `versions/` + per-snapshot manifests (FR-P7/C10).
  5. The archive tree + catalog export is readable with zero custom code on a second OS (no links, no FS-specific features); `extract`/`cat` resolve content by hash or `<slug>:<path>` from CAS/archive (NFR-6, FR-D7).

**Plans**: TBD

### L10: Verify + Retire *(M5)*

**Goal**: Produce machine-checkable per-drive verification proofs and retire drives with certificates and physical-action checklists.
**Depends on**: L9 (verified archive)
**Requirements**: FR-D6, FR-V3, FR-V4, FR-V5, FR-R3
**Success Criteria** (what must be TRUE):

  1. `verify-drive <id>` produces a machine-checkable proof (`v_unaccounted` = 0 rows) that every catalogued file is verified-in-archive, approved-skip, or excluded/waived (FR-V3).
  2. `retire <device-slug>` requires an FR-V3 pass for every volume, flips device status, and prints a physical-action checklist; retirement is refused when V3 fails for any volume (FR-V4).
  3. `locate` reports every drive holding a sighting of any object/path/archive file and issues an explicit physical drive request when a read is needed (FR-D6).
  4. Static HTML reports and per-drive retirement certificates generate and are browsable without the tool (FR-R3).
  5. An optional random-sample byte-compare of k files per drive passes at retirement (FR-V5).

**Note**: drives may be retired before L12 (Photos) runs — safe because everything L12 needs (EXIF dates from L3's metadata pass; companion micro-units locked at L2) is already in the catalog/CAS by L10.

**Plans**: TBD

### L11: Living Archive *(M6)*

**Goal**: Run the finished archive as a continuous, crash-safe `INGEST/` watcher across macOS/Linux/Windows, with scheduled integrity sweeps and single-binary ergonomics.
**Depends on**: L9 (materialization/apply), L10 (verification)
**Requirements**: FR-V6, FR-W1, FR-W2, FR-W3, FR-W4, FR-W5, FR-W6, NFR-8, NFR-12
**Success Criteria** (what must be TRUE):

  1. `watch` monitors `INGEST/` via FS events plus startup and slow-timer rescan so no file is missed across restarts, and `--once` drains on demand while coexisting with drive pipelines under a shared apply lock (FR-W1/W6).
  2. Each file flows quiesce → hash → dedup → stage(rename) → classify → place, fully evented, and always ends in exactly one of `INGEST/` / `_duplicates/` / `_rejected/` / CAS / archive even when the watcher is killed at any step (FR-W2/W4).
  3. A reviewed auto-apply policy (threshold, eligible categories, sensitive handling) governs placement, `INGEST/<taxonomy-node>/` subdirs boost Tier-1 confidence, and a daily digest plus `status` counts report activity (FR-W3/W5).
  4. Scheduled `verify-archive` sweeps (quarterly full or rolling 100%/quarter) run and log/report any damage (FR-V6).
  5. CI is green on macOS/Linux/Windows with OS-specifics confined to the platform adapter, a one-command `uv tool install` CLI installs with single-TOML config, and a 1-week unattended soak processes INGEST drops end-to-end (drop → archived + verified) (NFR-8/12).

**Plans**: TBD

### L12: Photos *(M4 — STRETCH)*

**Goal**: Reorganize photos and videos into date-structured memories — an in-archive migration (à la FR-D7/P6 machinery), no re-staging — optionally exposed through an external read-only Immich library.
**Depends on**: L9 (photos already archived in the general taxonomy); safe to run after L10 retirement because its inputs (EXIF dates, companion micro-units) were captured at L2/L3
**Requirements**: FR-F1, FR-F4 (conditional on Immich opt-in)
**Optional/stretch**: FR-F3 (Immich external library deploy), FR-F5 (iPhoto/Aperture/Photos library extraction)
**Note**: FR-F2 (companion pairing) moved to L2 as micro-units — nothing photo-specific remains on the critical path.
**Success Criteria** (what must be TRUE):

  1. Photos and videos materialize under `memories/{photos,videos}/YYYY/YYYY-MM-DD[_event]/` derived from EXIF date → earliest mtime → `date-uncertain/` fallback, including missing/garbage-date corpora (FR-F1).
  2. Companion micro-units (locked at L2) move together through the reorganization.
  3. If Immich is opted in, the archive `memories` tree is browsable as an external read-only library and near-duplicate review is exercisable via Immich's duplicate utility (FR-F4, conditional).

**Plans**: TBD

## Progress

**Execution Order:**
Layers execute in numeric order: 1 → 2 → 3 → 4 → 5 → 6 → 7 → 8 → 9 → 10 → 11 → (12 stretch)

| Layer | Plans Complete | Status | Completed |
|-------|----------------|--------|-----------|
| L1. Scan + Catalog | 11/11 | Complete | 2026-07-06 |
| L2. Unit lock-in | 0/TBD | Not started — next | - |
| L3. Select | 0/TBD | Not started | - |
| L4. Dedup | 0/TBD | Not started | - |
| L5. Ingest / CAS | 0/TBD | Not started | - |
| L6. Classify — algorithmic | 9/9 (shared w/ L7, as Phase 3) | Done, provisional (re-run vs L5) | 2026-07-08* |
| L7. Classify — LLM | 9/9 (shared w/ L6, as Phase 3) | Done, provisional (re-run vs L5; gate pending) | 2026-07-08* |
| L8. Plan | 0/TBD | Not started | - |
| L9. Materialize | 0/TBD | Not started | - |
| L10. Verify + Retire | 0/TBD | Not started | - |
| L11. Living Archive | 0/TBD | Not started | - |
| L12. Photos (stretch) | 0/TBD | Not started | - |

\* Completed as unified Phase 3 (M2) under the previous walking-skeleton structure, against the raw catalog; provisional pending re-run against L5's CAS keep-set and the label-free M2 gate.
