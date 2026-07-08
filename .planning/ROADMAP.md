# Roadmap: diskarchiver

## Overview

diskarchiver consolidates ~50 accumulated, mostly-offline, heavily-duplicated USB sticks and
drives into one organized, human-browsable archive — with machine-checkable proof that every
source file is either hash-verified in the archive or explicitly reviewed-out before a drive is
retired (G1). The journey follows the SPEC §15 milestone spine: first a read-only walking
skeleton that scans and catalogs real drives resumably (M0), then disposition + content-addressed
staging + cross-drive dedup (M1), then two-tier/two-stage classification against a local-only LLM
(M2), then reviewed plan → verified archive materialization (M3), then the family-photo pipeline
(M4), then drive verification + retirement certificates (M5), and finally the continuous
`INGEST/` living-archive watcher across OSes (M6). Each phase ends at a working, demonstrable
capability with its own gate. Mode: Vertical MVP — each phase is an end-to-end slice, not a
horizontal layer.

## Phases

**Phase Numbering:**

- Integer phases (1, 2, 3): Planned milestone work (one phase per SPEC §15 milestone)
- Decimal phases (2.1, 2.2): Urgent insertions (marked with INSERTED)

Decimal phases appear between their surrounding integers in numeric order.

- [x] **Phase 1: Walking Skeleton (M0)** - Read-only resumable scan + BLAKE3 catalog with mandatory human drive identification, health monitoring, and status (11 plans: 7 original + 3 blocker gap-closures 01-08..01-10 + 1 review gap-closure 01-11 for WR-02/WR-03; verified 13/14 must-haves, 2 hardware-gated items tracked in 01-HUMAN-UAT.md) (completed 2026-07-06)
- [ ] **Phase 2: Disposition, Ingest & Dedup (M1)** - Tier-1 keep/skip disposition, content-addressed staging with write-path verification, and cross-drive dedup reporting
- [ ] **Phase 3: Classification (M2)** - Two-tier (rules + local-only LLM), two-stage placement classification with auditability and validated throughput (all 9 plans executed; verification gaps_found — FR-C7 exemplar wiring gap + live M2 pilot pending)
- [ ] **Phase 4: Archive (M3)** - Reviewed move-plan → verified, metadata-preserving, tool-independent archive materialized by atomic rename
- [ ] **Phase 5: Photos (M4)** - Date-organized memories with companion-file pairing preserved (optional Immich library)
- [ ] **Phase 6: Retirement (M5)** - Machine-checkable per-drive verification proofs and drive retirement with certificates
- [ ] **Phase 7: Living Archive (M6)** - Continuous crash-safe INGEST watcher, scheduled integrity sweeps, cross-OS CI

## Phase Details

### Phase 1: Walking Skeleton (M0)

**Goal**: Scan real drives read-only into a resumable BLAKE3 catalog, gated by mandatory human drive identification and drive-health monitoring, with a global status view.
**Mode:** mvp
**Depends on**: Nothing (first phase)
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

### Phase 2: Disposition, Ingest & Dedup (M1)

**Goal**: Decide keep/skip for every catalogued object and stage the keep set into content-addressed storage with write-path verification, alongside cross-drive dedup and novelty reporting.
**Mode:** mvp
**Depends on**: Phase 1
**Requirements**: FR-D4, FR-S6, FR-S7, FR-S8, FR-S9, FR-S11, FR-S12, FR-I1, FR-I2, FR-I3, FR-I4, FR-I5, FR-I6, FR-I7, FR-I8, FR-Q1, FR-Q2, FR-Q3, FR-C9, FR-R4, NFR-4, NFR-5, NFR-10, NFR-13
**Success Criteria** (what must be TRUE):

  1. Tier-1 disposition assigns `keep`/`skip:<reason>` to every object after indexing; junk auto-skips, macOS bundles and containers are recorded as units, and sensitive material (wallets/keys/seed phrases) and Time Machine trees always force `keep` and dominate skip (FR-C9/S6/S7/S8/S11/S12).
  2. `preflight-dest` validates the NFR-10 destination capability set including cross-directory atomic rename between `staging/`/`INGEST/`/`archive/`; `ingest`/`apply` refuse when the rename probe fails (FR-I7/I8, NFR-10).
  3. `ingest <slug>` copies exactly the keep set to the CAS, fsyncs, and re-hashes from the destination before marking `staged`; skip objects are catalogued but never staged; an interrupted copy is restarted and a partial object is never recorded as staged; `ingest --pending` completes deferred copies on re-attach (FR-I1/I2/I3/I4/I5).
  4. `dupes` reports duplicate factor overall and per-drive, largest groups, and per-drive novelty on a 10-drive corpus (`dupes` <30 s), with unique objects and their full location sets first-class queryable, plus same-content/same-name reports (FR-Q1/Q2/Q3, NFR-4).
  5. ≥3 drives scan+classify+stage concurrently with near-linear scaling (≤1.3× slowest drive); a nightly `catalog.sqlite` snapshot lands on the destination and the WAL catalog survives a crash with ≤1 day re-scan cost; lifecycle transitions are timestamped in the event log (FR-D4/I6/R4, NFR-5/13).

**Plans**: TBD

### Phase 3: Classification (M2)

**Goal**: Classify the unique-object remainder into taxonomy placements via deterministic Tier-1 rules then a local-only LLM, with full per-classification auditability and validated compute ceiling.
**Mode:** mvp
**Depends on**: Phase 2
**Requirements**: FR-Q4, FR-C1, FR-C2, FR-C3, FR-C4, FR-C5, FR-C7, NFR-7, NFR-11
**Optional/stretch**: FR-C8 (Tier-2 run estimator + hard caps; effectively required to enforce NFR-7), FR-S10 (thumbnail sidecars), FR-C6 (vision-assisted image classification), FR-Q5 (catalog subset export)
**Success Criteria** (what must be TRUE):

  1. A user-editable versioned taxonomy defines archive structure; Tier-1 deterministic placement rules cover ≥80% of unique objects, are re-runnable and auditable, and every hit records its `rule_id` (FR-C1/C2).
  2. Tier-2 local-LLM classification handles the remainder in batches over a pluggable local-only provider (OpenAI-compatible + native Ollama); structured per-stage outputs carry confidence, below-threshold routes to a review queue, and low-confidence dispositions default to `keep` never a silent skip (FR-C3/C4, NFR-11).
  3. Every classification records tier, `rule_id | model+prompt_version`, `input_digest`, and timestamp, giving full auditability and re-run idempotency (FR-C5).
  4. A 1k-object pilot against the local endpoint produces acceptable review results and validates the NFR-7 full-corpus ≤~2-week wall-clock projection; manual corrections compile into few-shot examples / new rules that improve later batches (NFR-7, FR-C7).
  5. Path-provenance aggregation per object (ranked directory names) is available as a classification input signal (FR-Q4).

**Plans**: 9 plans (8 waves)

**Wave 1**

- [x] 03-01-PLAN.md — Groundwork: categories.yaml→toml (zero-dep loader) + synthetic M1-catalog test fixture

**Wave 2** *(03-02 and 03-04 touch disjoint files — run concurrently)*

- [x] 03-02-PLAN.md — Tier-1 placement engine (FR-C2, mirrors disposition/rules.py) + FR-Q4 path-provenance
- [x] 03-04-PLAN.md — NEW llm/ provider layer core (NFR-11 protocol + mock, single FR-C4 schema→GBNF/JSON-schema, prompt_version, retry ladder) — mock-testable

**Wave 3**

- [x] 03-03-PLAN.md — `classify --tier1` + ≥80% coverage harness + D3-12 taxonomy second-level finalization (FR-C1/C2)

**Wave 4**

- [x] 03-05-PLAN.md — Tier-2 orchestration: D3-04 upstream filter + Q-18 batch packer + Q-20 tree-verdict keep-dominance + `classify --tier2` (FR-C3/C4/C5, FR-C9/C10 disposition half)

**Wave 5**

- [x] 03-06-PLAN.md — FR-C8 estimator + hard caps (`estimate`) + real localhost-only OpenAI-compat + Ollama adapters + two-adapter parity IT. **FR-C8 done; NFR-7 estimator/code path only + NFR-11 parity live-proof DEFERRED** (blocking-human runtime/model install resolved "write adapters, defer live install")

**Wave 6**

- [x] 03-07-PLAN.md — 1k-object pilot (D3-10 bars, D3-11 calibration, NFR-7 projection) + FR-C7 correction miner (the M2 gate artifact)

**Wave 7** *(SEPARABLE / de-scopable)*

- [x] 03-08-PLAN.md — Vision slice: FR-S10 thumbnails (CAS→sidecar) + FR-C6 vision classify; blocking-human vision-model install + OR-5 de-scope decision

**Wave 8**

- [x] 03-09-PLAN.md — FR-Q5 `export` catalog subsets JSON/CSV (zero-dep) + parquet behind verified optional dep

### Phase 4: Archive (M3)

**Goal**: Compile approved classifications into a reviewed, deterministic move-plan and materialize a verified, metadata-preserving, tool-independent archive tree by atomic rename — reading only CAS and catalog.
**Mode:** mvp
**Depends on**: Phase 3
**Requirements**: FR-D7, FR-C10, FR-P1, FR-P2, FR-P3, FR-P4, FR-P5, FR-P6, FR-P7, FR-V1, FR-V2, NFR-6
**Success Criteria** (what must be TRUE):

  1. `plan` compiles approved classifications into a concrete move-plan with deterministic collision resolution and produces HTML/markdown per-category review artifacts + a diffable plan file, approvable whole-category / subtree / per-item (FR-P1/P2).
  2. `apply` materializes first placements by atomic same-device rename and subsequent placements by re-hashed copy, is idempotent and resumable (a partial failure leaves the catalog accurate), and reads no source drive (FR-P3/P4/P5).
  3. Every archived file is hash-verified (staged re-hash inherited by renames, copies re-hashed) and `verify-archive` runs a full re-hash sweep matching the catalog as the precondition for retirement/cleanup (FR-V1/V2).
  4. File metadata is restored on the destination (mtime = best-known original, birthtime = earliest across sightings) and remains authoritative in the catalog/`_meta`; Time Machine sets fold losslessly into `latest/` + `versions/` + per-snapshot manifests (FR-P7/C10).
  5. The archive tree + catalog export is readable with zero custom code on a second OS (no links, no FS-specific features), `extract`/`cat` resolve content by hash or `<slug>:<path>` from CAS/archive, and a taxonomy change regenerates an in-archive migration plan rather than re-staging (NFR-6, FR-D7/P6).

**Plans**: TBD

### Phase 5: Photos (M4)

**Goal**: Organize photos and videos into date-structured memories with companion files preserved together, optionally exposed through an external read-only Immich library.
**Mode:** mvp
**Depends on**: Phase 4
**Requirements**: FR-F1, FR-F2, FR-F4 (conditional on Immich opt-in)
**Optional/stretch**: FR-F3 (Immich external library deploy), FR-F5 (iPhoto/Aperture/Photos library extraction)
**Success Criteria** (what must be TRUE):

  1. Photos and videos materialize under `memories/{photos,videos}/YYYY/YYYY-MM-DD[_event]/` derived from EXIF date → earliest mtime → `date-uncertain/` fallback, including missing/garbage-date corpora (FR-F1).
  2. Companion files (RAW+JPEG, video+THM, Live Photo HEIC+MOV, XMP/AAE) move together and are never deduped apart (FR-F2).
  3. If Immich is opted in, the archive `memories` tree is browsable as an external read-only library and near-duplicate review is exercisable via Immich's duplicate utility (FR-F4, conditional).

**Plans**: TBD

### Phase 6: Retirement (M5)

**Goal**: Produce machine-checkable per-drive verification proofs and retire drives with certificates and physical-action checklists.
**Mode:** mvp
**Depends on**: Phase 4 (verified archive); photos (Phase 5) contribute to a complete accounting where present
**Requirements**: FR-D6, FR-V3, FR-V4, FR-V5, FR-R3
**Success Criteria** (what must be TRUE):

  1. `verify-drive <id>` produces a machine-checkable proof (`v_unaccounted` = 0 rows) that every catalogued file is verified-in-archive, approved-skip, or excluded/waived (FR-V3).
  2. `retire <device-slug>` requires an FR-V3 pass for every volume, flips device status, and prints a physical-action checklist; retirement is refused when V3 fails for any volume (FR-V4).
  3. `locate` reports every drive holding a sighting of any object/path/archive file and issues an explicit physical drive request when a read is needed (FR-D6).
  4. Static HTML reports and per-drive retirement certificates generate and are browsable without the tool (FR-R3).
  5. An optional random-sample byte-compare of k files per drive passes at retirement (FR-V5).

**Plans**: TBD

### Phase 7: Living Archive (M6)

**Goal**: Run the finished archive as a continuous, crash-safe `INGEST/` watcher across macOS/Linux/Windows, with scheduled integrity sweeps and single-binary ergonomics.
**Mode:** mvp
**Depends on**: Phase 4 (materialization/apply), Phase 6 (verification)
**Requirements**: FR-V6, FR-W1, FR-W2, FR-W3, FR-W4, FR-W5, FR-W6, NFR-8, NFR-12
**Success Criteria** (what must be TRUE):

  1. `watch` monitors `INGEST/` via FS events plus startup and slow-timer rescan so no file is missed across restarts, and `--once` drains on demand while coexisting with drive pipelines under a shared apply lock (FR-W1/W6).
  2. Each file flows quiesce → hash → dedup → stage(rename) → classify → place, fully evented, and always ends in exactly one of `INGEST/` / `_duplicates/` / `_rejected/` / CAS / archive even when the watcher is killed at any step (FR-W2/W4).
  3. A reviewed auto-apply policy (threshold, eligible categories, sensitive handling) governs placement, `INGEST/<taxonomy-node>/` subdirs boost Tier-1 confidence, and a daily digest plus `status` counts report activity (FR-W3/W5).
  4. Scheduled `verify-archive` sweeps (quarterly full or rolling 100%/quarter) run and log/report any damage (FR-V6).
  5. CI is green on macOS/Linux/Windows with OS-specifics confined to the platform adapter, a one-command `uv tool install` CLI installs with single-TOML config, and a 1-week unattended soak processes INGEST drops end-to-end (drop → archived + verified) (NFR-8/12).

**Plans**: TBD

## Progress

**Execution Order:**
Phases execute in numeric order: 1 → 2 → 3 → 4 → 5 → 6 → 7

| Phase | Plans Complete | Status | Completed |
|-------|----------------|--------|-----------|
| 1. Walking Skeleton (M0) | 11/11 | Complete    | 2026-07-06 |
| 2. Disposition, Ingest & Dedup (M1) | 0/TBD | Not started | - |
| 3. Classification (M2) | 9/9 | Complete   | 2026-07-08 |
| 4. Archive (M3) | 0/TBD | Not started | - |
| 5. Photos (M4) | 0/TBD | Not started | - |
| 6. Retirement (M5) | 0/TBD | Not started | - |
| 7. Living Archive (M6) | 0/TBD | Not started | - |
