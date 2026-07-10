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
end-to-end milestone. The layer order follows the data dependencies. On 2026-07-10 (quick
260710-k1r) a verification reset voided all prior completion claims and inserted Catalogue as its
own layer L2, renumbering to 13 layers.

```
L1 scan → L2 catalogue → L3 lock units → L4 select → L5 dedup → L6 ingest(CAS)
   → L7 classify-rules → L8 classify-LLM → L9 plan → L10 materialize → L11 verify/retire
   → L12 living archive → L13 photos (stretch)
```

SPEC §15 milestones map onto layers as: M0→L1 · M1→L4/L5/L6 · M2→L7/L8 · M3→L9/L10 ·
M4→L13 (stretch) · M5→L11 · M6→L12. L2 (Catalogue) and L3 (Unit lock-in) are net-new scope.
G1 "retire a drive with proof" first exists at **L11** — accepted trade-off for a single-user
campaign; the FR-C8 estimator / NFR-7 projection / pilot mechanisms remain as intra-layer
gates against wasted full-corpus compute, and a canary-drive smoke pass may be run through
all layers before committing any expensive full-corpus run.

**History note:** L1 was executed as Phase 1 (M0) and the old Classify layers were executed as
Phase 3 (M2) under the previous structure; that code is preserved as UNVERIFIED inventory, NOT
progress. The 2026-07-10 reset (quick 260710-k1r) voids all prior completion/verification
claims; every layer re-verifies from scratch under its corpus-wide gate.

## Layers

**Layer Numbering:**

- Integer layers (1, 2, 3): planned pipeline stages
- Decimal layers (2.1, 2.2): urgent insertions (marked with INSERTED)

Decimal layers appear between their surrounding integers in numeric order.

- [ ] **L1: Scan + Catalog** *(was Phase 1 / M0 — code built, unverified inventory)* - Read-only resumable scan + BLAKE3 catalog with mandatory human drive identification, health monitoring, and status (11 plans executed previously; verification VOID — re-verify from scratch)
- [ ] **L2: Catalogue** *(NEW — enrichment + validation gate)* - Reconcile scan-kind vocabulary with the Tier-1 rule packs, run a full EXIF/metadata pass over every row, complete inline content signals; machine-checkable catalog-completeness gate
- [ ] **L3: Unit lock-in** *(was L2; net-new scope, FR-U1)* - Structural-unit detection (codebases, bundles, containers, TM trees, companion micro-units) + human lock gate; locked units are never split downstream
- [ ] **L4: Select** *(was L3; M1 part — code built as Phase 2, unverified)* - keep/skip verdict for every catalogued object, unit keep-dominance, sensitive/TM forced-keep, junk filter
- [ ] **L5: Dedup** *(was L4; M1 part — code built as Phase 2, unverified)* - Unit-aware unique-object analysis + cross-drive novelty/dupes reporting
- [ ] **L6: Ingest / CAS** *(was L5; M1 part — code built as Phase 2, unverified)* - Copy the unique keep-set into content-addressed storage with write-path verification
- [ ] **L7: Classify — algorithmic** *(was L6; Phase 3 / M2 part — code built, unverified)* - Tier-1 deterministic placement rules + taxonomy
- [ ] **L8: Classify — LLM** *(was L7; Phase 3 / M2 part — code built, unverified)* - Tier-2 local-only LLM remainder
- [ ] **L9: Plan** *(was L8; M3 part)* - Compile approved classifications into a reviewed, diffable, human-approved move-plan
- [ ] **L10: Materialize** *(was L9; M3 part)* - Verified, metadata-preserving, tool-independent archive materialized by atomic rename; locked units placed intact
- [ ] **L11: Verify + Retire** *(was L10; M5)* - Machine-checkable per-drive verification proofs and drive retirement with certificates
- [ ] **L12: Living Archive** *(was L11; M6)* - Continuous crash-safe INGEST watcher, scheduled integrity sweeps, cross-OS CI
- [ ] **L13: Photos** *(was L12; M4 — STRETCH)* - Date-organized memories reorganization (in-archive migration, no re-staging); optional Immich library

## Layer Details

### L1: Scan + Catalog *(was Phase 1: Walking Skeleton / M0 — executed 2026-07-06 as Phase 1; verification VOID 2026-07-10)*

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

**Plans**: 11 plans executed previously as Phase 1 — verification VOID (only scan exercised; catalog contents were never validated). Historical inventory below, NOT progress.
**Wave 1**

- [ ] 01-01-PLAN.md — Skeleton A: uv scaffold + CLI group (--config) + WAL SQLite catalog (single-writer, §10, binding + free-space columns) + Platform adapter (identity incl free space)

**Wave 2** *(blocked on Wave 1 completion)*

- [ ] 01-02-PLAN.md — Skeleton B: thin scan pipeline + wired register/attach/scan/status (slug override, free space, persisted binding, --config) → real BLAKE3 hash, e2e GREEN

**Wave 3** *(blocked on Wave 2 completion)*

- [ ] 01-03-PLAN.md — Identity gate: mandatory human attach (confirm/correct/new) + physical description + persisted binding resolved by scan + contradiction blocking (FR-D1/D3/D3a)

**Wave 4** *(blocked on Wave 3 completion)*

- [ ] 01-04-PLAN.md — Drive health: SMART tri-state at attach + two-profile read-error/latency monitor + suspect halt + session-scoped --accept-risk waiver (FR-D5)

**Wave 5** *(blocked on Wave 4 completion)*

- [ ] 01-05-PLAN.md — Walk fidelity + inline content signals: NFC+raw path/flags/birthtime + MIME/EXIF/encoding (FR-S1/S5)

**Wave 6** *(blocked on Wave 5 completion)*

- [ ] 01-06-PLAN.md — Resumable scan: kill-9 resume + read-error capture + NFR-1 no-source-write audit + caffeinate wrap (FR-S3/S4, NFR-1/2/9)

**Wave 7** *(blocked on Wave 6 completion)*

- [ ] 01-07-PLAN.md — Status dashboard + FR-R2 JSONL/events audit trail + NFR-3 concurrent-drive throughput benchmark (FR-R1/R2, NFR-3)

#### Gap Closure *(verification found 3 blocker/partial gaps; plans 01-08..01-10)*

**Gap-Closure Wave 1** *(01-08 and 01-10 touch disjoint files — run concurrently)*

- [ ] 01-08-PLAN.md — Gap #1: walk-time `stat()` failure recorded as a durable files.error row and never aborts the scan; poison file becomes a resume-skip member; escaping exception leaves scans row resumable (FR-S4, FR-S1, NFR-2)
- [ ] 01-10-PLAN.md — Gap #3: resolve the backing `/dev` device node before SMART probe so a real prefail is observable on macOS; end-to-end prefail gate flags suspect + blocks scan without --accept-risk (FR-D5)

**Gap-Closure Wave 2** *(01-09 shares commands/scan.py with 01-08 — blocked on 01-08)*

- [ ] 01-09-PLAN.md — Gap #2: fail-fast CatalogWriter (observable thread death, timeout-based submit, non-blocking close) + scan-command failure surfaced as ClickException with scans row left resumable — no silent row loss, no indefinite hang (NFR-2)

#### Review Gap Closure *(01-REVIEW.md WR-02/WR-03 — developer elected to close before phase done)*

**Review Gap-Closure Wave 1**

- [ ] 01-11-PLAN.md — WR-02: scans.errors/files_seen derived from committed truth so a resumed generation's reported tally matches the files table (G1 proof); WR-03: an unreadable directory (scandir EACCES / dir-stat failure) recorded as a durable files.error row instead of silently vanishing, closing the file-vs-directory FR-S4 asymmetry (FR-S4, FR-S1, FR-R1, NFR-2)

### L2: Catalogue *(NEW — enrichment + validation gate)*

**Goal**: Enrich every catalogued row to the completeness downstream stages require, and prove it with a machine-checkable catalog-completeness gate. Reconcile the scan-kind vocabulary with the Tier-1 rule packs, run a full EXIF/metadata pass over every row, and finish all inline content signals — so no later stage is blocked by missing catalog data. (This is the old Select-gate reconciliation work pulled forward and made first-class.)
**Depends on**: L1
**Requirements**: validation gate — no net-new FR ID. Owns the corpus-wide completeness of FR-S5's content signals (inline capture stays at L1), the scan-kind ↔ rule-pack vocabulary reconciliation that unblocks L7's ≥80% coverage, and the EXIF-date prerequisite for FR-F1 (L13).
**Success Criteria** (what must be TRUE):

  1. Scan-kind vocabulary reconciled with the Tier-1 rule-pack keys (image_raster/image_raw/exif_camera, audio+music_tags, docs_*, archives|disk_images, …) — every catalogued file's kind maps into a rule-pack category; the 0%-Tier-1-coverage vocab mismatch (the top M2 blocker) is closed at the catalog level.
  2. A full EXIF/metadata pass has run over every eligible row (not just the ~1,418/89,426 sampled at scan) so EXIF dates, camera signals, and content signals are populated corpus-wide.
  3. A machine-checkable catalog-completeness check is the layer gate: every row is either fully enriched or explicitly flagged (kind-known, signals-attempted), and the gate reports zero silently-incomplete rows.
  4. Catalogue is re-runnable and stable: a re-run over an unchanged catalog produces identical enrichment output and gate result.

**Plans**: TBD

### L3: Unit lock-in *(was L2; net-new scope, FR-U1)*

**Goal**: Identify every directory tree that must retain its complete internal structure — codebases, macOS bundles, containers, Time Machine sets, companion-file micro-units — propose them ranked, and have the human **lock** them before any downstream stage can split them.
**Depends on**: L2
**Requirements**: FR-U1 (new), FR-S7, FR-S8, FR-S12, FR-F2 (as companion micro-units)
*(bundle/TM/container detection code built previously as Phase 2 / M1 — see .planning/phases/02-disposition-ingest-dedup-m1/ (15 plans); UNVERIFIED inventory, not progress. FR-U1 lock machinery is net-new.)*
**Semantics** ("never deduped apart" = four guarantees; storage is NOT one of them):

  - Storage unchanged: CAS stores one blob per hash regardless.
  - Selection (L4): a file inside a kept unit cannot be skipped because its content exists elsewhere — the unit's keep verdict dominates (extends Q-20 keep-dominance to all locked units).
  - Dedup accounting (L5): unit-internal files count as part of the unit, not free-floating dupes; whole-unit duplication still detected via `tree_hash`.
  - Placement (L9/L10): the unit's full internal tree is reproduced at its archive location; duplicate content needed both inside a unit and standalone is placed twice — first by atomic rename, subsequent by re-hashed copy (the existing FR-P4 mechanism).

**Success Criteria** (what must be TRUE):

  1. Unit detection has run over the entire catalog: VCS roots (.git/.hg/.svn), package manifests, macOS bundles, Time Machine trees, disk-image contents, and FR-F2 companion groups (RAW+JPEG, video+THM, HEIC+MOV, XMP/AAE) as micro-units.
  2. High-confidence classes (VCS roots, bundles, TM) auto-lock by rule; ambiguous trees go to a ranked human review list with bulk approve — every auto-lock rule's output and every human decision is recorded (G5: tool proposes, human disposes).
  3. Nesting rule enforced: **outermost lock wins** for placement; inner units are recorded but travel with their parent (decided 2026-07-10).
  4. Locks recorded in the catalog (`tree_instances`, keyed by `tree_hash`) — re-runnable and auditable; a re-run proposes no new un-reviewed candidates.
  5. No downstream stage (L4 select, L5 dedup, L9/L10 plan/materialize) can split a locked unit.

**Plans**: TBD

### L4: Select *(was L3; M1 part)*

**Goal**: Decide keep/skip for every catalogued object — catalog-only, cheap, honoring unit keep-dominance.
**Depends on**: L3
*(code built previously as Phase 2 / M1 — .planning/phases/02-disposition-ingest-dedup-m1/ (15 plans); UNVERIFIED inventory, not progress.)*
**Requirements**: FR-C9, FR-S6, FR-S11, FR-D4, FR-R4
**Success Criteria** (what must be TRUE):

  1. Tier-1 selection assigns `keep`/`skip:<reason>` to every catalogued object; junk auto-skips (FR-S6); sensitive material (wallets/keys/seed phrases) always forces `keep` and dominates skip (FR-S11); Time Machine trees and all locked units honor keep-dominance (FR-C9, L3 semantics).
  2. Lifecycle transitions (`registered→scanned→…`) timestamped in the event log (FR-D4, FR-R4).
  3. Selection is re-runnable and stable: a re-run over an unchanged catalog produces identical verdicts.

**Plans**: TBD

### L5: Dedup *(was L4; M1 part)*

**Goal**: Compute the unit-aware unique-object set and cross-drive novelty/duplication reports over the whole corpus.
**Depends on**: L4
*(code built previously as Phase 2 / M1 — .planning/phases/02-disposition-ingest-dedup-m1/; UNVERIFIED inventory, not progress.)*
**Requirements**: FR-Q1, FR-Q2, FR-Q3, FR-S9, NFR-4
**Success Criteria** (what must be TRUE):

  1. Unique objects and their full location sets are first-class queryable (FR-Q1); `dupes` reports duplicate factor overall and per-drive, largest groups, and per-drive novelty on a 10-drive corpus in <30 s (FR-Q2, NFR-4); same-content/same-name reports available (FR-Q3).
  2. Dedup accounting is unit-aware: unit-internal files are counted as part of their unit, never reported as free-floating duplicates; whole-unit duplicates detected via `tree_hash`; no locked unit split.
  3. Per-scan completion summary reports files, bytes, errors, novelty %, throughput (FR-S9).
  4. Reports are stable across a re-run on an unchanged catalog.

**Plans**: TBD

### L6: Ingest / CAS *(was L5; M1 part)*

**Goal**: Copy exactly the unique keep-set into content-addressed storage with write-path verification — the corpus's one expensive bus-crossing.
**Depends on**: L5
*(code built previously as Phase 2 / M1 — .planning/phases/02-disposition-ingest-dedup-m1/; UNVERIFIED inventory, not progress.)*
**Requirements**: FR-I1, FR-I2, FR-I3, FR-I4, FR-I5, FR-I6, FR-I7, FR-I8, NFR-5, NFR-10, NFR-13
**Success Criteria** (what must be TRUE):

  1. `preflight-dest` validates the NFR-10 destination capability set including cross-directory atomic rename between `staging/`/`INGEST/`/`archive/`; `ingest`/`apply` refuse when the rename probe fails (FR-I7/I8, NFR-10).
  2. `ingest <slug>` copies exactly the keep set to the CAS, fsyncs, and re-hashes from the destination before marking `staged`; skip objects are catalogued but never staged; an interrupted copy is restarted and a partial object is never recorded as staged; `ingest --pending` completes deferred copies on re-attach (FR-I1/I2/I3/I4/I5).
  3. ≥3 drives scan+select+stage concurrently with near-linear scaling (≤1.3× slowest drive) (NFR-13).
  4. A nightly `catalog.sqlite` snapshot lands on the destination and the WAL catalog survives a crash with ≤1 day re-scan cost (FR-I6, NFR-5).

**Plans**: TBD

### L7: Classify — algorithmic *(was L6; Phase 3 / M2, Tier-1 half)*

**Goal**: Tier-1 deterministic placement rules + versioned taxonomy cover ≥80% of the unique keep-set, re-runnable and fully audited.
**Depends on**: L6 (for the honest corpus-wide run; code already built)
**Requirements**: FR-C1, FR-C2, FR-Q4
**Inventory**: code built as Phase 3 (M2), UNVERIFIED — not progress. Ran against the raw catalog before L2–L6 existed; blocked at 0% real Tier-1 coverage by the scan-kind/rule-pack vocab mismatch (now owned by **L2 Catalogue's** gate). Re-verify from scratch against L6's keep-set.
**Success Criteria** (what must be TRUE):

  1. A user-editable versioned taxonomy defines archive structure; Tier-1 deterministic placement rules cover ≥80% of the unique keep-set, are re-runnable and auditable, and every hit records its `rule_id` (FR-C1/C2).
  2. Locked units are classified as single objects (tree verdicts), never member-by-member.
  3. Path-provenance aggregation per object (ranked directory names) is available as a classification input signal (FR-Q4).

### L8: Classify — LLM *(was L7; Phase 3 / M2, Tier-2 half)*

**Goal**: Classify the post-L7 remainder via a local-only LLM within the NFR-7 compute ceiling, with full per-classification auditability.
**Depends on**: L7
**Requirements**: FR-C3, FR-C4, FR-C5, FR-C7, NFR-7, NFR-11
**Optional/stretch**: FR-C8 (run estimator + hard caps; effectively required to enforce NFR-7), FR-S10 (thumbnail sidecars), FR-C6 (vision-assisted image classification), FR-Q5 (catalog subset export)
**Inventory**: code built as Phase 3 (M2), UNVERIFIED — not progress. Live dry-run proven 300/300 but the label-free gate run (NFR-7) and NFR-11 parity were never completed and content excerpts need L6's CAS. Re-verify from scratch against L6's keep-set.
**Success Criteria** (what must be TRUE):

  1. Tier-2 local-LLM classification handles the post-L7 remainder in batches over a pluggable local-only provider (OpenAI-compatible + native Ollama); structured per-stage outputs carry confidence, below-threshold routes to a review queue, and low-confidence selections default to `keep` never a silent skip (FR-C3/C4, NFR-11).
  2. Every classification records tier, `rule_id | model+prompt_version`, `input_digest`, and timestamp (FR-C5).
  3. The label-free gate passes: NFR-7 projection within the ~2-week ceiling + FR-C2 coverage + taxonomy-fit + structural zero-unreviewed-skip + rule-agreement on the decidable selection subset; manual corrections compile into few-shot examples / new rules (FR-C7).

#### Classification plan history *(executed as unified Phase 3 before the relayer; verification VOID — historical inventory, not progress; spans L7+L8)*

- [ ] 03-01-PLAN.md — Groundwork: categories.yaml→toml (zero-dep loader) + synthetic M1-catalog test fixture
- [ ] 03-02-PLAN.md — Tier-1 placement engine (FR-C2) + FR-Q4 path-provenance
- [ ] 03-04-PLAN.md — llm/ provider layer core (NFR-11 protocol + mock, FR-C4 schema→GBNF/JSON-schema, prompt_version, retry ladder)
- [ ] 03-03-PLAN.md — `classify --tier1` + ≥80% coverage harness + D3-12 taxonomy second-level finalization (FR-C1/C2)
- [ ] 03-05-PLAN.md — Tier-2 orchestration: D3-04 upstream filter + Q-18 batch packer + Q-20 tree-verdict keep-dominance + `classify --tier2` (FR-C3/C4/C5)
- [ ] 03-06-PLAN.md — FR-C8 estimator + hard caps + real localhost-only OpenAI-compat + Ollama adapters (NFR-7 live validation + NFR-11 parity live-proof DEFERRED pending manual install)
- [ ] 03-07-PLAN.md — 1k-object pilot + FR-C7 correction miner (rebuilt label-free by quick 260709-n2p)
- [ ] 03-08-PLAN.md — Vision slice: FR-S10 thumbnails + FR-C6 vision classify (de-scopable)
- [ ] 03-09-PLAN.md — FR-Q5 `export` catalog subsets JSON/CSV + parquet behind optional dep

### L9: Plan *(was L8; M3 part)*

**Goal**: Compile approved classifications into a concrete, deterministic, human-reviewable move-plan — the G5 boundary: this layer proposes, the human disposes, L10 executes.
**Depends on**: L8
**Requirements**: FR-P1, FR-P2, FR-P6
**Success Criteria** (what must be TRUE):

  1. `plan` compiles approved classifications into a concrete move-plan with deterministic collision resolution and produces HTML/markdown per-category review artifacts + a diffable plan file, approvable whole-category / subtree / per-item (FR-P1/P2).
  2. Locked units are planned as intact subtrees — a unit appears in the plan as one reviewable entry, never as splittable members.
  3. A taxonomy change regenerates an in-archive migration plan rather than re-staging (FR-P6).
  4. Every classified object appears in a compiled plan (corpus-wide completeness).

**Plans**: TBD

### L10: Materialize *(was L9; M3 part)*

**Goal**: Materialize the approved plan into a verified, metadata-preserving, tool-independent archive tree by atomic rename — reading only CAS and catalog.
**Depends on**: L9
**Requirements**: FR-P3, FR-P4, FR-P5, FR-P7, FR-V1, FR-V2, FR-C10, FR-D7, NFR-6
**Success Criteria** (what must be TRUE):

  1. `apply` materializes first placements by atomic same-device rename and subsequent placements by re-hashed copy, is idempotent and resumable (a partial failure leaves the catalog accurate), and reads no source drive (FR-P3/P4/P5).
  2. Locked units' internal trees are reproduced intact at their archive locations; duplicate content appearing both inside a unit and standalone is handled by FR-P4 re-hashed second placements.
  3. Every archived file is hash-verified (staged re-hash inherited by renames, copies re-hashed) and `verify-archive` runs a full re-hash sweep matching the catalog as the precondition for retirement/cleanup (FR-V1/V2).
  4. File metadata is restored on the destination (mtime = best-known original, birthtime = earliest across sightings) and remains authoritative in the catalog/`_meta`; Time Machine sets fold losslessly into `latest/` + `versions/` + per-snapshot manifests (FR-P7/C10).
  5. The archive tree + catalog export is readable with zero custom code on a second OS (no links, no FS-specific features); `extract`/`cat` resolve content by hash or `<slug>:<path>` from CAS/archive (NFR-6, FR-D7).

**Plans**: TBD

### L11: Verify + Retire *(was L10; M5)*

**Goal**: Produce machine-checkable per-drive verification proofs and retire drives with certificates and physical-action checklists.
**Depends on**: L10 (verified archive)
**Requirements**: FR-D6, FR-V3, FR-V4, FR-V5, FR-R3
**Success Criteria** (what must be TRUE):

  1. `verify-drive <id>` produces a machine-checkable proof (`v_unaccounted` = 0 rows) that every catalogued file is verified-in-archive, approved-skip, or excluded/waived (FR-V3).
  2. `retire <device-slug>` requires an FR-V3 pass for every volume, flips device status, and prints a physical-action checklist; retirement is refused when V3 fails for any volume (FR-V4).
  3. `locate` reports every drive holding a sighting of any object/path/archive file and issues an explicit physical drive request when a read is needed (FR-D6).
  4. Static HTML reports and per-drive retirement certificates generate and are browsable without the tool (FR-R3).
  5. An optional random-sample byte-compare of k files per drive passes at retirement (FR-V5).

**Note**: drives may be retired before L13 (Photos) runs — safe because everything L13 needs (EXIF dates from L2 Catalogue's metadata pass; companion micro-units locked at L3) is already in the catalog/CAS by L11.

**Plans**: TBD

### L12: Living Archive *(was L11; M6)*

**Goal**: Run the finished archive as a continuous, crash-safe `INGEST/` watcher across macOS/Linux/Windows, with scheduled integrity sweeps and single-binary ergonomics.
**Depends on**: L10 (materialization/apply), L11 (verification)
**Requirements**: FR-V6, FR-W1, FR-W2, FR-W3, FR-W4, FR-W5, FR-W6, NFR-8, NFR-12
**Success Criteria** (what must be TRUE):

  1. `watch` monitors `INGEST/` via FS events plus startup and slow-timer rescan so no file is missed across restarts, and `--once` drains on demand while coexisting with drive pipelines under a shared apply lock (FR-W1/W6).
  2. Each file flows quiesce → hash → dedup → stage(rename) → classify → place, fully evented, and always ends in exactly one of `INGEST/` / `_duplicates/` / `_rejected/` / CAS / archive even when the watcher is killed at any step (FR-W2/W4).
  3. A reviewed auto-apply policy (threshold, eligible categories, sensitive handling) governs placement, `INGEST/<taxonomy-node>/` subdirs boost Tier-1 confidence, and a daily digest plus `status` counts report activity (FR-W3/W5).
  4. Scheduled `verify-archive` sweeps (quarterly full or rolling 100%/quarter) run and log/report any damage (FR-V6).
  5. CI is green on macOS/Linux/Windows with OS-specifics confined to the platform adapter, a one-command `uv tool install` CLI installs with single-TOML config, and a 1-week unattended soak processes INGEST drops end-to-end (drop → archived + verified) (NFR-8/12).

**Plans**: TBD

### L13: Photos *(was L12; M4 — STRETCH)*

**Goal**: Reorganize photos and videos into date-structured memories — an in-archive migration (à la FR-D7/P6 machinery), no re-staging — optionally exposed through an external read-only Immich library.
**Depends on**: L10 (photos already archived in the general taxonomy); safe to run after L11 retirement because its inputs were captured at L2 Catalogue (EXIF dates) / L3 (companion micro-units)
**Requirements**: FR-F1, FR-F4 (conditional on Immich opt-in)
**Optional/stretch**: FR-F3 (Immich external library deploy), FR-F5 (iPhoto/Aperture/Photos library extraction)
**Note**: FR-F2 (companion pairing) moved to L3 as micro-units — nothing photo-specific remains on the critical path.
**Success Criteria** (what must be TRUE):

  1. Photos and videos materialize under `memories/{photos,videos}/YYYY/YYYY-MM-DD[_event]/` derived from EXIF date → earliest mtime → `date-uncertain/` fallback, including missing/garbage-date corpora (FR-F1).
  2. Companion micro-units (locked at L3) move together through the reorganization.
  3. If Immich is opted in, the archive `memories` tree is browsable as an external read-only library and near-duplicate review is exercisable via Immich's duplicate utility (FR-F4, conditional).

**Plans**: TBD

## Progress

**Execution Order:**
Layers execute in numeric order: 1 → 2 → 3 → 4 → 5 → 6 → 7 → 8 → 9 → 10 → 11 → 12 → (13 stretch)

| Layer | Verified Plans | Status | Completed |
|-------|----------------|--------|-----------|
| L1. Scan + Catalog | 0 | Not verified — code exists (Phase 1, 11 plans) UNVERIFIED; re-verify next | - |
| L2. Catalogue (NEW) | 0 | Not started | - |
| L3. Unit lock-in | 0 | Not started (FR-U1 net-new; detection code from Phase 2 unverified) | - |
| L4. Select | 0 | Not started — code exists (Phase 2 / M1) UNVERIFIED | - |
| L5. Dedup | 0 | Not started — code exists (Phase 2 / M1) UNVERIFIED | - |
| L6. Ingest / CAS | 0 | Not started — code exists (Phase 2 / M1) UNVERIFIED | - |
| L7. Classify — algorithmic | 0 | Not started — code exists (Phase 3 / M2) UNVERIFIED | - |
| L8. Classify — LLM | 0 | Not started — code exists (Phase 3 / M2) UNVERIFIED | - |
| L9. Plan | 0 | Not started | - |
| L10. Materialize | 0 | Not started | - |
| L11. Verify + Retire | 0 | Not started | - |
| L12. Living Archive | 0 | Not started | - |
| L13. Photos (stretch) | 0 | Not started | - |

Verification reset 2026-07-10 (quick 260710-k1r): all prior completion/verification claims voided. Executed Phases 1 (11 plans), 2 (.planning/phases/02-disposition-ingest-dedup-m1/, 15 plans) and 3 (9 plans) are preserved as UNVERIFIED inventory, not progress.
