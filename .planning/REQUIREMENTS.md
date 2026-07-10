# diskarchiver — v1 Requirements

**Source of truth:** `SPEC.md` (full normative text) and `research/` (desk-researched open
questions). REQ-IDs below **are** the spec's stable FR-*/NFR-* IDs so this file, `ROADMAP.md`,
and the SPEC §16 traceability matrix stay aligned. Priority: **[M]**ust · **[S]**hould · **[C]**ould.
`Mst` = target milestone (SPEC §15). **2026-07-10 (quick 260710-rpl):** the roadmap was
restructured from milestone-phases to pipeline-stage layers L1–L12; milestone tags are kept for
SPEC alignment and the Traceability table maps each requirement to its layer. FR-U1 is net-new
(no SPEC §15 milestone; layer L2).

Core value (drives all prioritization): **completeness with proof** — no drive retired without a
machine-checkable proof that every file is archived-and-verified or reviewed-out (G1).

---

## v1 Requirements

### Drive registration & identity (FR-D)

- [x] **FR-D1** [M] (M0): Register an attached volume — capture UUID, label, fs type, capacity,
  free space, hw serial, media class, and a mandatory free-text physical description.

- [x] **FR-D2** [M] (M0): Assign each drive a permanent catalog ID + human slug and print a
  suggested physical label.

- [x] **FR-D3** [M] (M0): Mandatory manual human identification on every attach — tool proposes a
  match, user confirms/corrects; never silently creates or resolves a drive record.

- [x] **FR-D3a** [M] (M0): `scan`/`ingest` refuse to run without a current user-confirmed
  attachment binding; identity-signal contradictions block until resolved.

- [x] **FR-D5** [M] (M0): Drive-health monitoring — SMART at attach + read-error/latency monitor
  during scan/ingest; failing state warns prominently and halts reads (`suspect` flag), resumed
  only by explicit `--accept-risk` waiver.

- [ ] **FR-D4** [M] (M1): Track drive lifecycle (`registered→scanned→classified→ingested→verified`)
  and device lifecycle (`active→retire-approved→retired`) with timestamped event-log transitions.

- [ ] **FR-D6** [M] (M5): `locate` — for any object/path/archive file, report every drive holding a
  sighting and issue an explicit physical drive request when a read is needed.

- [ ] **FR-D7** [M] (M3): `extract`/`cat` resolve content by hash or `<slug>:<path>` from CAS/archive
  without touching any source drive.

### Scanning & indexing (FR-S)

- [x] **FR-S1** [M] (M0): Recursive read-only walk recording per file: volume-relative path (raw +
  NFC), size, mtime, birthtime where available, and flags.

- [x] **FR-S2** [M] (M0): Compute BLAKE3-256 of full content for every regular file — no
  metadata-only shortcuts.

- [x] **FR-S3** [M] (M0): Resumable scans — checkpoint continuously; re-run after interruption
  continues without rework or duplicate rows.

- [x] **FR-S4** [M] (M0): Per-file read errors recorded (path, errno, offset) and never abort the
  scan; error manifest blocks retirement until waived.

- [x] **FR-S5** [M] (M0): Extract lightweight content signals inline (MIME sniff, EXIF/QuickTime
  metadata, text-encoding sniff) so classification never needs the source drive.

- [ ] **FR-S6** [M] (M1): Junk/system-noise filter — catalogued but auto-classified `skip:junk` by
  Tier-1; user-editable versioned config.

- [ ] **FR-S7** [M] (M1): macOS bundle detection — record bundle as a unit + its members;
  classification treats bundles atomically.

- [ ] **FR-S11** [M] (M1): Sensitive-material detection (wallets, keys, seed phrases, credentials);
  sensitive always wins → forces `keep` + `sensitive/` placement; Tier-1 patterns + Tier-2 confirm.

- [ ] **FR-S12** [M] (M1): Time Machine backup-tree detection (HFS+ and APFS) recorded as protected
  tree instances, exempt from disposition skipping.

- [ ] **FR-S8** [S] (M1): Detect container files (zip/7z/rar/tar/dmg/iso/mbox/PST); record
  `container=true` + member listing where cheap. (Whole-keep v1; recursion out of scope, OR-3.)

- [ ] **FR-S9** [S] (M1): Per-scan completion summary — files, bytes, errors, novelty %, throughput.

### Structural units (FR-U) — added 2026-07-10 (quick 260710-rpl)

- [ ] **FR-U1** [M] (L2): Structural-unit lock-in — directory trees that must retain their
  complete internal structure (VCS-rooted codebases, package-manifest projects, macOS bundles,
  containers, Time Machine sets, and FR-F2 companion groups as micro-units) are auto-detected
  and ranked; high-confidence classes auto-lock by rule, ambiguous trees go to a bulk-approvable
  human review list (G5). Locked units are recorded in `tree_instances` keyed by `tree_hash` and
  are **never split** by selection (unit keep-dominance), dedup accounting (members counted as
  part of the unit; whole-unit dupes via `tree_hash`), or materialization (internal tree
  reproduced intact; content needed in multiple placements handled by FR-P4 re-hashed copies).
  CAS storage stays one-blob-per-hash. Nesting: **outermost lock wins**; inner units are
  recorded but travel with their parent.

### Ingest / staging CAS (FR-I)

- [ ] **FR-I7** [M] (M1): Destination conformance preflight (`preflight-dest`) validating the NFR-10
  capability set — incl. cross-directory atomic rename between `staging/`/`INGEST/`/`archive/`.

- [ ] **FR-I8** [M] (M1): CAS co-location — `staging/`, `INGEST/`, `archive/` on one filesystem;
  `apply`/`watch` refuse if the rename probe failed.

- [ ] **FR-I1** [M] (M1): `ingest <slug>` copies each disposition-`keep` `pending` object to the CAS,
  fsynced then re-hashed from destination before marking `staged` (write-path verification).

- [ ] **FR-I2** [M] (M1): Ingest covers exactly the keep set; skip objects catalogued, never staged.
- [ ] **FR-I3** [M] (M1): Content leaves CAS only via verified `apply` rename; `cleanup` refused
  unless the object is verified in-archive or covered by an approved decision.

- [ ] **FR-I4** [M] (M1): Interrupted copies detected (temp-name + atomic rename) and restarted; a
  partial object is never recorded as staged.

- [ ] **FR-I6** [M] (M1): Nightly `catalog.sqlite` snapshot copied to the destination.
- [ ] **FR-I5** [S] (M1): Ingest degrades gracefully when the destination is unavailable;
  `ingest --pending` completes deferred copies on re-attach.

### Deduplication & catalog queries (FR-Q)

- [x] **FR-Q1** [M] (M1): Unique objects + their full location sets are first-class queryable entities.
- [x] **FR-Q2** [M] (M1): `dupes` reporting — duplicate factor overall/per-drive; largest groups;
  per-drive novelty.

- [x] **FR-Q3** [M] (M1): Same-content-different-name and same-name-different-content reports (SQL views).
- [x] **FR-Q4** [S] (M2): Path-provenance aggregation per object (ranked directory names) as a
  classification input signal.

### Classification (FR-C)

- [x] **FR-C9** [M] (M1): Disposition stage — per-object `keep`/`skip:<reason>` decided after
  indexing; application *data* is keep; sensitive + Time Machine always keep; keep dominates.

- [x] **FR-C1** [M] (M2): User-editable versioned taxonomy defines archive structure + placement rules.
- [x] **FR-C2** [M] (M2): Tier-1 deterministic rules engine (MIME/ext/EXIF/path/size/junk/sensitive/TM);
  auditable, re-runnable, every hit records the rule; target ≥80% of unique objects.

- [x] **FR-C3** [M] (M2): Tier-2 local-LLM classification for the remainder — batched, unique objects
  only, catalog signals + bounded content excerpts (placement stage).

- [x] **FR-C4** [M] (M2): Structured per-stage LLM outputs with confidence; below threshold → review
  queue; low-confidence dispositions default to `keep`, never a silent skip.

- [x] **FR-C5** [M] (M2): Every classification records tier, rule_id|model+prompt_version,
  input_digest, timestamp — full auditability + re-run idempotency.

- [x] **FR-C10** [M] (M3): Time Machine backups retained losslessly — every file version kept;
  materialization folds snapshots into `latest/` + `versions/` + per-snapshot `.tsv` manifests.

- [x] **FR-C7** [S] (M2): Feedback loop — manual corrections compiled into few-shot examples / new
  Tier-1 rules so later batches improve.

### Planning, review & apply (FR-P)

- [ ] **FR-P1** [M] (M3): `plan` compiles approved classifications into a concrete move-plan with
  deterministic collision resolution.

- [ ] **FR-P2** [M] (M3): Human review artifacts — HTML/markdown per-category summary + diffable plan
  file; approval granularity whole-category / subtree / per-item.

- [ ] **FR-P3** [M] (M3): `apply` materializes approved rows by atomic same-device rename (first
  placement) / re-hashed copy (subsequent placements) CAS → archive.

- [ ] **FR-P4** [M] (M3): `apply` is idempotent and resumable; partial failure leaves the catalog accurate.
- [ ] **FR-P5** [M] (M3): Nothing in `plan`/`apply` reads source drives — CAS + catalog suffice.
- [ ] **FR-P7** [M] (M3): File-metadata preservation — mtime = best-known original; birthtime =
  earliest across sightings; set on destination where capable, always authoritative in catalog/`_meta`.

- [ ] **FR-P6** [S] (M3): Plan re-generation after taxonomy changes produces an in-archive *migration*
  plan, not re-staging.

### Verification & retirement (FR-V)

- [ ] **FR-V1** [M] (M3): Every archived file hash-verified (staged re-hash at ingest; renames inherit;
  copies re-hashed).

- [ ] **FR-V2** [M] (M3): `verify-archive` — full re-hash sweep vs catalog; precondition for retirement
  and CAS cleanup.

- [ ] **FR-V3** [M] (M5): `verify-drive <id>` — machine-checkable proof every catalogued file is
  verified-in-archive, approved-skip, or excluded/waived (`v_unaccounted` = 0 rows).

- [ ] **FR-V4** [M] (M5): `retire <device-slug>` — requires FR-V3 pass for every volume; flips device
  status; prints physical-action checklist.

- [ ] **FR-V6** [M] (M6): Continuous tool-level integrity — scheduled `verify-archive` sweeps
  (quarterly full or rolling 100%/quarter); damage logged/reported.

- [ ] **FR-V5** [S] (M5): Random-sample byte-compare of k files per drive at retirement (paranoia check).

### Photo pipeline (FR-F) — moved to trailing stretch layer L12 on 2026-07-10, except FR-F2

- [ ] **FR-F2** [M] (M4→L2): Companion-file pairing preserved (RAW+JPEG, video+THM, Live Photo
  HEIC+MOV, XMP/AAE) — move together, never dedup apart. **Stays Must on the critical path:
  folded into FR-U1 as micro-units, satisfied at L2 (lock) / L4 (dedup) / L9 (materialize).**

- [ ] **FR-F1** [S] (M4, L12 stretch — was [M]): Photos/videos materialize under
  `memories/{photos,videos}/YYYY/YYYY-MM-DD[_event]/` from EXIF date → earliest mtime →
  `date-uncertain/`. In-archive migration after L9; EXIF-date capture prerequisite bound to
  L3's metadata pass so retirement (L10) can precede this layer safely.

### Reporting & UX (FR-R)

- [x] **FR-R1** [M] (M0): `status` global dashboard — drives by lifecycle stage, bytes at each stage,
  review-queue depth, INGEST backlog/lag, error counts, health flags.

- [x] **FR-R2** [M] (M0): Structured JSONL logging of every mutating operation + catalog `events`
  table; every object's history reconstructible.

- [ ] **FR-R4** [M] (M1): Event log with timestamps for all lifecycle transitions.
- [ ] **FR-R3** [S] (M5): Static HTML report generation (browsable without the tool) for review
  artifacts + per-drive retirement certificates.

### INGEST watcher (FR-W)

- [ ] **FR-W1** [M] (M6): `watch` monitors `INGEST/` via FS events + startup/slow-timer rescan so no
  file is missed across restarts.

- [ ] **FR-W2** [M] (M6): Per-file flow — quiesce → hash → dedup → stage(rename) → classify → place;
  every step evented; nothing left stranded in `INGEST/`.

- [ ] **FR-W3** [M] (M6): Explicit reviewed auto-apply policy (threshold, eligible categories,
  sensitive handling); daily digest + `status` counts.

- [ ] **FR-W4** [M] (M6): Crash-safety — every step idempotent/resumable; a file is always in exactly
  one of INGEST / _duplicates / _rejected / CAS / archive.

- [ ] **FR-W5** [S] (M6): Placement hints — `INGEST/<taxonomy-node>/…` subdir boosts Tier-1 confidence.
- [ ] **FR-W6** [S] (M6): Service lifecycle — foreground `watch` (external supervision) or `--once`
  drain; coexists with drive pipelines; shares the apply lock.

### Non-functional (NFR)

- [x] **NFR-1** [M] (M0): Source immutability — no code path writes to source drives; read-only mount
  where possible; enforced in code.

- [x] **NFR-2** [M] (M0): Resumability everywhere — any command killed at any point resumes without
  data loss or duplicate work (kill -9 chaos tests).

- [x] **NFR-3** [M] (M0): Throughput — hash+ingest sustains each drive's sequential read speed
  (≥250 MB/s USB3 SSD); catalog inserts batched (≥5k rows/s aggregate).

- [ ] **NFR-4** [M] (M1): Scale — catalog performant at 10 M file rows / 4 M objects; indexed hash
  lookups <1 ms; `dupes` <30 s.

- [ ] **NFR-5** [M] (M1): Crash-safe catalog — WAL + nightly snapshot; catalog loss costs ≤1 day
  re-scan, never staged content.

- [ ] **NFR-6** [M] (M3): Portability of output — archive tree + catalog export readable with zero
  custom code on any OS; no links, no FS-specific features.

- [ ] **NFR-10** [M] (M1): Destination filesystem agnosticism — operate on any destination meeting the
  minimal capability set; everything beyond feature-probed, never assumed; survives wholesale relocation.

- [x] **NFR-11** [M] (M2): Pluggable **local-only** LLM provider behind one interface
  (`classify_batch`/`estimate_run`/capabilities); OpenAI-compatible + native Ollama adapters; no cloud.

- [ ] **NFR-12** [M] (M6): OS portability — runs on macOS (full v1), Linux, Windows; OS-specifics
  confined to the platform adapter; CI green on all three.

- [ ] **NFR-13** [M] (M1): Multi-volume parallelism — N attached volumes = N concurrent pipelines with
  near-linear scaling; one slow drive never stalls another (≤1.3× slowest drive).

- [ ] **NFR-7** [S] (M2): Tier-2 compute ceiling — full-corpus classification within ~2 weeks
  wall-clock on the primary workstation (validated via OR-6; enforced by FR-C8 caps).

- [ ] **NFR-8** [S] (M6): Single-binary ergonomics — one `uv tool install` CLI; config in one TOML;
  only long-running process is the optional watcher.

---

## v1 Optional / Stretch (Could-priority — pulled in per milestone if warranted)

- [x] **FR-C8** [C] (M2): Tier-2 run estimator + hard caps (object count, token estimate, projected
  wall-clock; max-objects/max-hours). *(Effectively required to enforce NFR-7.)*

- [x] **FR-S10** [C] (M2): Optional thumbnail sidecar extraction into the CAS (cost/benefit per OR-5).
- [ ] **FR-C6** [C] (M2): Vision-assisted classification for unlabelled images (depends FR-S10, OR-5/6).
- [ ] **FR-F3** [C] (M4, optional): Immich deploy as external read-only library over `archive/memories`;
  Postgres dumps to `_meta/`. Host chosen at opt-in.

- [ ] **FR-F4** [S] (M4, if Immich): Near-duplicate review via Immich's duplicate utility (OR-1).
- [ ] **FR-F5** [C] (M4): iPhoto/Aperture/Photos library extraction (osxphotos + raw-folder fallback, OR-4).
- [x] **FR-Q5** [C] (M2+): `export` of catalog subsets to JSON/CSV/parquet.
- [x] **NFR-9** [C] (M0+): Unattended sessions — sleep inhibited via platform adapter; notify on
  completion/error.

---

## v2 / Deferred (post-M5, per SPEC §18)

- [ ] Near-duplicate photo pHash pass in the catalog — only if Immich's re-encode recall proves
  insufficient on real data (OR-1).

- [ ] Video near-duplicate / re-encode detection — ship v1 exact-only; assess prevalence post-M5 (OR-2).
- [ ] Email-store mini-pipeline (mbox → per-message index) — only if container/email volumes cross the
  materiality bar measured in M1 (OR-3).

- [ ] Transcode-on-archive policy for at-risk formats (HEIC→JPEG, RAW→DNG) for a precious subset;
  2045 estate/durability runbook usability test (OR-9).

---

## Out of Scope (SPEC §4 Non-goals — explicit boundaries)

- Multi-user / server / GUI product polish (NG1) — CLI + HTML reports suffice.
- Byte-perfect forensic drive imaging (NG2).
- Perceptual/near-duplicate dedup as a *blocking* feature (NG3) — exact-content only in v1.
- Automated deletion of anything, anywhere (NG4) — the tool proposes; the human disposes.
- Offsite backup / encryption / redundancy (NG5) — job ends at a verified local archive.
- Failing-drive rescue/imaging (NG6) — detect and halt only.
- Filesystem drivers (NG7) — host-OS-mountable filesystems only.
- Cloud LLM adapters (DD-12, A3) — Tier-2 is local-only.
- Recursive hashing inside containers in v1 (OR-3) — containers ingested whole.

---

## Traceability

Layer → requirement mapping (remapped 2026-07-10, quick 260710-rpl, from the milestone-phase
structure to pipeline-stage layers L1–L12; milestone tags retained for SPEC §15/§16 alignment).
SPEC §16 holds the requirement → verification-method matrix. All critical-path **Must** and
**Should** requirements are mapped to exactly one layer — **100% coverage, no orphans**.
Stretch items (Could-priority plus the L12 photo layer) are listed separately (non-blocking).

| Requirement | Pri | Milestone | Layer | Status |
|-------------|-----|-----------|-------|--------|
| FR-D1 | M | M0 | L1 | Complete (Phase 1) |
| FR-D2 | M | M0 | L1 | Complete (Phase 1) |
| FR-D3 | M | M0 | L1 | Complete (Phase 1) |
| FR-D3a | M | M0 | L1 | Complete (Phase 1) |
| FR-D5 | M | M0 | L1 | Complete (Phase 1) |
| FR-S1 | M | M0 | L1 | Complete (Phase 1) |
| FR-S2 | M | M0 | L1 | Complete (Phase 1) |
| FR-S3 | M | M0 | L1 | Complete (Phase 1) |
| FR-S4 | M | M0 | L1 | Complete (Phase 1) |
| FR-S5 | M | M0 | L1 | Complete (Phase 1) |
| FR-R1 | M | M0 | L1 | Complete (Phase 1) |
| FR-R2 | M | M0 | L1 | Complete (Phase 1) |
| NFR-1 | M | M0 | L1 | Complete (Phase 1) |
| NFR-2 | M | M0 | L1 | Complete (Phase 1) |
| NFR-3 | M | M0 | L1 | Complete (code; hardware sign-off in 01-HUMAN-UAT.md) |
| FR-U1 | M | — (new) | L2 | Pending |
| FR-S7 | M | M1 | L2 | Pending |
| FR-S12 | M | M1 | L2 | Pending |
| FR-S8 | S | M1 | L2 | Pending |
| FR-F2 | M | M4→L2 | L2 (+L4/L9 guarantees) | Pending — folded into FR-U1 micro-units |
| FR-C9 | M | M1 | L3 | Code-complete (built in Phase 3; corpus run pending) |
| FR-S6 | M | M1 | L3 | Pending |
| FR-S11 | M | M1 | L3 | Pending |
| FR-D4 | M | M1 | L3 | Pending |
| FR-R4 | M | M1 | L3 | Pending |
| FR-Q1 | M | M1 | L4 | Pending |
| FR-Q2 | M | M1 | L4 | Pending |
| FR-Q3 | M | M1 | L4 | Pending |
| FR-S9 | S | M1 | L4 | Pending |
| NFR-4 | M | M1 | L4 | Pending |
| FR-I7 | M | M1 | L5 | Pending |
| FR-I8 | M | M1 | L5 | Pending |
| FR-I1 | M | M1 | L5 | Pending |
| FR-I2 | M | M1 | L5 | Pending |
| FR-I3 | M | M1 | L5 | Pending |
| FR-I4 | M | M1 | L5 | Pending |
| FR-I6 | M | M1 | L5 | Pending |
| FR-I5 | S | M1 | L5 | Pending |
| NFR-5 | M | M1 | L5 | Pending |
| NFR-10 | M | M1 | L5 | Pending |
| NFR-13 | M | M1 | L5 | Pending |
| FR-C1 | M | M2 | L6 | Done, provisional (re-run vs L5 keep-set) |
| FR-C2 | M | M2 | L6 | Done, provisional (0%-coverage vocab blocker → L3 gate) |
| FR-Q4 | S | M2 | L6 | Done, provisional |
| FR-C3 | M | M2 | L7 | Done, provisional (re-run vs L5 keep-set) |
| FR-C4 | M | M2 | L7 | Done, provisional |
| FR-C5 | M | M2 | L7 | Done, provisional |
| FR-C7 | S | M2 | L7 | Done, provisional |
| NFR-7 | S | M2 | L7 | Pending (live label-free gate run) |
| NFR-11 | M | M2 | L7 | Code-complete (parity live-proof pending) |
| FR-P1 | M | M3 | L8 | Pending |
| FR-P2 | M | M3 | L8 | Pending |
| FR-P6 | S | M3 | L8 | Pending |
| FR-P3 | M | M3 | L9 | Pending |
| FR-P4 | M | M3 | L9 | Pending |
| FR-P5 | M | M3 | L9 | Pending |
| FR-P7 | M | M3 | L9 | Pending |
| FR-V1 | M | M3 | L9 | Pending |
| FR-V2 | M | M3 | L9 | Pending |
| FR-C10 | M | M3 | L9 | Pending |
| FR-D7 | M | M3 | L9 | Pending |
| NFR-6 | M | M3 | L9 | Pending |
| FR-D6 | M | M5 | L10 | Pending |
| FR-V3 | M | M5 | L10 | Pending |
| FR-V4 | M | M5 | L10 | Pending |
| FR-V5 | S | M5 | L10 | Pending |
| FR-R3 | S | M5 | L10 | Pending |
| FR-V6 | M | M6 | L11 | Pending |
| FR-W1 | M | M6 | L11 | Pending |
| FR-W2 | M | M6 | L11 | Pending |
| FR-W3 | M | M6 | L11 | Pending |
| FR-W4 | M | M6 | L11 | Pending |
| FR-W5 | S | M6 | L11 | Pending |
| FR-W6 | S | M6 | L11 | Pending |
| NFR-8 | S | M6 | L11 | Pending |
| NFR-12 | M | M6 | L11 | Pending |

### Optional / stretch (non-blocking — Could-priority items plus the L12 photo layer)

| Requirement | Pri | Milestone | Layer | Status |
|-------------|-----|-----------|-------|--------|
| NFR-9 | C | M0+ | L1 | Optional (implemented) |
| FR-C8 | C | M2 | L7 | Optional (effectively required for NFR-7; implemented) |
| FR-S10 | C | M2 | L7 | Optional (implemented) |
| FR-C6 | C | M2 | L7 | Optional |
| FR-Q5 | C | M2+ | L7 | Optional (implemented) |
| FR-F1 | S (was M) | M4 | L12 | Stretch (moved 2026-07-10; EXIF-date prerequisite bound to L3) |
| FR-F4 | S | M4 | L12 | Stretch (conditional on Immich opt-in) |
| FR-F3 | C | M4 | L12 | Stretch/Optional |
| FR-F5 | C | M4 | L12 | Stretch/Optional |

**Coverage summary:** 63 Must + 12 Should = 75 critical-path requirements mapped across layers
L1–L11 (100%; includes net-new FR-U1 and FR-F2 relocated to L2). FR-F1 (demoted M→S) and FR-F4
moved to the L12 stretch layer alongside 7 Could-priority items. No `v2 / Deferred` or
`Out of Scope` items mapped.
