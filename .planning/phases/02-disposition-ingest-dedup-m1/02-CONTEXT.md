# Phase 2: Disposition, Ingest & Dedup (M1) - Context

**Gathered:** 2026-07-07
**Status:** Ready for planning

<domain>
## Phase Boundary

Decide `keep`/`skip:<reason>` for every catalogued object via **directory-granularity Tier-1
disposition** (sensitive material and Time Machine members force-kept as file-level rescues),
stage the keep set into a content-addressed store (CAS) on the destination with write-path
verification (fsync + re-hash-from-destination), and report cross-drive duplication + per-drive
novelty. Delivers the SPEC §15 M1 milestone.

**In scope (M1 requirements):** FR-D4, FR-S6, FR-S7, FR-S8, FR-S9, FR-S11, FR-S12, FR-I1, FR-I2,
FR-I3, FR-I4, FR-I5, FR-I6, FR-I7, FR-I8, FR-Q1, FR-Q2, FR-Q3, FR-C9, FR-R4, NFR-4, NFR-5,
NFR-10, NFR-13.

**M1 gate (SPEC §15):** 10 drives scanned+classified+staged, ≥3 concurrently; a duplicate-factor
report; `preflight-dest` passes on the user's real runtime mount.

**Explicitly NOT this phase:**
- **Tier-2 LLM disposition** of ambiguous directories/trees → Phase 3 (M2); M1 is Tier-1 rules
  only, and any directory no rule confidently skips defaults to `keep`.
- **Placement classification / taxonomy finalization** (FR-C1–C8, except the FR-C9 disposition
  stage) → Phase 3 (M2).
- **`plan`/`review`/`apply`** archive materialization, collision resolution, metadata restoration,
  Time Machine *folding* (FR-C10 materialization), HTML review packs (FR-P2) → Phase 4 (M3).
- **`verify-archive`/`verify-drive`/`retire`** → Phases 4/6.
- **Photo pipeline, INGEST watcher** → Phases 5/7.

Sensitive detection and Time Machine detection are M1 (**detection + force-keep only**); the
lossless Time Machine *materialization* fold is M3.
</domain>

<decisions>
## Implementation Decisions

### Disposition — granularity & tiers (FR-C9)
- **D2-01 (LOCKED): Disposition decisions are made at DIRECTORY granularity, not per-file.** A
  directory is retained or skipped as a whole. There is no per-file keep/skip decision surface.
  This is the user's explicit simplification and governs the entire review UX (D2-11).
- **D2-02: Object disposition derives from directory decisions by keep-dominance.** A unique
  object is `keep` if *any* directory it was sighted in (across all drives) is retained; it is
  `skip` only if *every* sighting sat in a skipped directory. This composes the SPEC §8.5
  per-object keep-dominance rule up from directory-level decisions — no conflict with FR-C9.
- **D2-03: M1 disposition is Tier-1 deterministic rules only.** Rules operate on directory
  paths / tree markers / junk lists. Any directory no rule confidently skips defaults to `keep`
  (safe). Tier-2 LLM disposition of ambiguous trees is deferred to M2 (OR-6 infra lands there).
- **D2-04: Two mandatory file-level RESCUE exceptions (never skip, only keep more):**
  1. **Sensitive** hits are force-kept individually even inside a skipped directory (FR-S11) —
     skipping `Backup of old PC/` must never silently destroy a `wallet.dat` (G1).
  2. **Time Machine members** are always kept even inside an otherwise-skippable tree (FR-C10/S12).
  These are the *only* file-level exceptions to D2-01.
- **D2-05: Junk-pattern files are auto-filtered invisibly at the file level, everywhere.** The
  `config/junk.yaml` patterns (`.DS_Store`, `Thumbs.db`, `desktop.ini`, `._*` AppleDouble, etc.)
  are dropped automatically even inside *retained* directories, applied silently and **NOT shown
  in the review manifest** (they are never a judgment call). This keeps the archive clean without
  reintroducing file-level *decisions*. Files remain catalogued (`skip:junk`) for completeness (G1).

### Sensitive-material detection (FR-S11)
- **D2-06: Recall-first posture — over-flag.** Any plausible match flags `sensitive`. A false
  positive costs one extra kept file under `sensitive/`; a false negative loses a wallet/key at
  retirement (breaks G1). Bias hard toward over-flagging.
- **D2-07: Detection runs in the disposition pass, single-touch (G2).** Filename/path/magic
  signals come from catalog data already captured in M0 (no re-read). The bounded content sniff
  (BIP39 / Monero 25-word mnemonics, PEM/OPENSSH/PGP key blocks, high-entropy `.env`, WIF & EVM
  hex keys) reads the *source* only while the drive is attached during the capture/ingest session
  — not a separate re-scan.
- **D2-08: Tier-1 patterns only in M1.** The FR-S11 Tier-2 LLM-confirmation pass for ambiguous
  hits is deferred to M2. Recall-first over-flagging already errs safe.
- **D2-09: `config/sensitive.yaml` (does not exist yet) is authored this phase (Q-14/OR-7).**
  Claude drafts it from the SPEC §8.2 seed plus the user's named tools; user reviews before lock.
  **User-named coverage to guarantee:** Electrum (`default_wallet`, `~/.electrum/wallets/*`,
  JSON w/ `seed_version`+`keystore`); MultiBit / MultiBit HD (`*.wallet`, `*.key`,
  `mbhd.wallet.aes`, `mbhd.spvchain`); Bitcoin Core/Qt (`wallet.dat`); **browser-extension wallet
  vaults** MetaMask (`nkbihfbeogaeaoehlefnkodbefgpgknn`), Rabby
  (`acmacodkjbdgmoleebolmdjonilkdbch`), Trust (`egjidjbpglichdcondbcbdnbeeppgdph`) — detected by
  **extension-id path pattern + encrypted-vault JSON signature** `{"data":…,"iv":…,"salt":…}` in
  browser-profile LevelDB (`.ldb`/`.log`); Monero CLI (`*.keys`, `<wallet>.address.txt`, **25-word
  mnemonic** — distinct wordlist from BIP39); plaintext seeds (BIP39 12/24-word + Monero 25-word);
  plaintext private keys (WIF `5`/`K`/`L…`, bare/`0x` 64-hex EVM). Browser-extension vaults sit
  inside app-data trees that disposition would skip — the sensitive flag (D2-04) force-keeps them.

### Ingest — CAS staging & the fused pass (FR-I*, §11.2)
- **D2-10: Fused hash+stage is the PRIMARY path from the start, via a new `capture <slug>` verb.**
  `capture` reads a drive once and, in that single read, hashes + catalogs + broadly tees keep
  candidates into the CAS (§11.2.4). The user typically has the destination mounted during scans,
  so fusion is the norm.
- **D2-11: `scan <slug>` stays PURE read-only-into-catalog (M0 behavior preserved).** The fused
  path is the *separate* `capture` verb — `scan` is not overloaded and not modified. `scan` remains
  for destination-absent / index-only / re-verify runs; `capture` is the campaign workhorse.
- **D2-12: Broad teeing.** During `capture`, tee to CAS *anything not matching a skip rule* (not
  just unoverturnable keeps) — maximizes single-read coverage. Source stays read-only; only the
  destination CAS is written.
- **D2-13: Skip-manifest approval (Gate 1) gates apply/retire, NOT CAS writes.** Broad teeing
  writes bytes to CAS before the skip manifest is approved; this is safe because CAS is reversible
  and skips are about what is *left behind at retirement*, not what enters CAS. Consequence
  (NEW cleanup case beyond FR-I3's reject-cleanup): teed objects whose final disposition is `skip`
  must be **auto-cleaned from CAS** and never counted as staged-keep. This is a deliberate,
  documented reconciliation of §8.6.1's "approval before copying begins" with the fused pass.
- **D2-14: The separate `ingest` pass is still required** (not either/or with fusion) for:
  ambiguous objects that resolve to `keep` and weren't teed; deferred copies (`ingest --pending`,
  FR-I5) when the destination was absent; and the M0-already-scanned drives (scanned before the
  CAS existed). `ingest` also runs the interactive skip-manifest approval (Gate 1).
- **D2-15: Write-path verification unchanged from SPEC.** Copy to `staging/objects/<b3:0-2>/<b3-hex>`
  via temp-name + atomic rename, fsync, re-hash from destination before marking `staged`
  (FR-I1/I4). Partial object never recorded as staged.

### Skip-manifest review UX (§8.6.1, Gate 1)
- **D2-16: The manifest is a collapsible DIRECTORY TREE, not a reason-grouped list.** The user
  reviews by walking the folder hierarchy (how they know their drives), with the skip *reason* as a
  per-directory annotation. Fully-uniform skip-subtrees collapse to one line (e.g.
  `Backup of old PC/Windows/ → skip:os · 812k files · 38 GB`), expandable to any depth; siblings
  sorted by impact (bytes/count).
- **D2-17: The COMPLETE manifest (every skip-containing directory) is always available** — written
  to a plain, greppable/diffable file per drive — never truncated to a top-N. Terminal-native
  rendering, no HTML dependency in M1 (rich HTML review is M3/FR-P2; FR-R3 HTML is stretch).
- **D2-18: Approve/skip/defer per directory node, cascading to its subtree; a more-specific child
  decision overrides its parent's cascade** (skip a folder, retain one subfolder inside it). Approved
  while the drive is attached. Every decision is a status transition (DD-7) + an event (FR-R4).

### Destination & preflight (FR-I7/I8, NFR-10)
- **D2-19: Runtime destination = a single large external SSD/HDD formatted APFS** (macOS-native),
  holding `staging/` + `INGEST/` + `archive/` on one filesystem (FR-I8). Atomic cross-directory
  rename is trivially satisfied; birthtime is settable; content stays plain-file portable (NFR-6)
  even though APFS is not natively Windows/Linux-mountable. **Note:** APFS default is
  case-INSENSITIVE — `preflight-dest` records this; it matters for path-collision handling at M3
  materialization, not for the hash-addressed CAS in M1.
- **D2-20: `preflight-dest` hard-blocks only the FATAL capability set;** everything else
  warns-and-degrades. Fatal (block capture/ingest/apply): cross-directory atomic rename / no EXDEV
  (FR-I8), basic create/rename/delete, free-space reporting. Degrade (catalog + `_meta` stay
  authoritative, DD-9): birthtime settability, case-sensitivity behavior, mtime granularity,
  path-length beyond a safe floor.
- **D2-21: Catalog snapshot (FR-I6) fires on drive-completion (advance to `ingested`) + an explicit
  `snapshot` command;** no nightly timer. Meets the roadmap "≤1 day re-scan cost" gate and gives
  control on long single-drive runs.

### Config & rule packs (resolved during planning, 2026-07-07)
- **D2-22: Rule packs are TOML, loaded via the existing `tomllib` path.** OQ-1 (surfaced by
  research + pattern-mapping): `config.py` is tomllib-only and nothing in `src/` loads YAML, so the
  SPEC-named `config/*.yaml` seeds have no loader. Decision: **convert `config/junk.yaml` +
  `config/bundles.yaml` to `.toml`, and author `config/sensitive.toml`** (D2-09) in TOML. Zero new
  dependencies — honors the locked §7.2 stack AND the NFR-8 "single-TOML config" goal. Rule packs
  stay user-editable and catalog-versioned exactly as SPEC FR-S6/S7/C2 require; only the on-disk
  format changes from the SPEC's illustrative `.yaml` filenames. No `PyYAML` dependency is added.

### Claude's Discretion
- **Sensitive content-sniff bound (D2-07):** exact type gate (text/`.json`/`.txt`/`.env`/`.pem`/
  small binaries) + size ceiling — a tunable config parameter; keep it tight enough to bound read
  cost while covering the tiny files where seeds/keys live.
- **Catalog snapshot mechanism (D2-21, Q-31):** safe copy of the live-WAL DB — SQLite Online Backup
  API vs `VACUUM INTO` — planner/researcher call.
- **`dupes`/`report` presentation (FR-Q2/Q3):** content is SPEC-locked (duplicate factor overall +
  per-drive, largest groups, per-drive novelty, same-content/same-name views). Default to terminal
  table + `--json` matching the M0 status ethos; optional HTML is stretch (FR-R3).
- **Bulk-approval affordances (D2-18):** whole-subtree / whole-drive bulk actions and any
  confidence-band shortcuts — planner call, grounded in the Tier-1 rule set.
- **Fused-pass eligibility mechanics, bounded write pool, per-drive concurrency** — per SPEC §11.1;
  planner/researcher tuning.
- **Exact new schema (M1):** create the deferred SPEC §10 tables — `tree_instances`, `objects`
  (view/table over `files` grouped by hash), `classifications`, `exclusions`, and the dedup +
  `v_unaccounted` views; populate the M1 `files` columns (`tree_instance_id`, `bundle_root`,
  `companion_group`, `flags` bits: container/sensitive-hit). Follow SPEC §10 exactly; extend, never
  migrate (per R-OQ2).
</decisions>

<canonical_refs>
## Canonical References

**Downstream agents MUST read these before planning or implementing.**

### Normative contract (READ FIRST)
- `SPEC.md` — the full normative contract. Directly relevant M1 sections:
  - §8.2 (FR-S6 junk, FR-S7 bundles, FR-S8 containers, FR-S9 per-scan summary, **FR-S11 sensitive**,
    **FR-S12 Time Machine detection**)
  - §8.3 (**FR-I1–I8** ingest/CAS: write-path verification, interrupted-copy restart, deferred
    ingest, nightly snapshot, `preflight-dest`, CAS co-location)
  - §8.4 (**FR-Q1–Q3** dedup: objects view, `dupes` report, same-content/same-name views)
  - §8.5 (**FR-C9 disposition** — reason vocabulary, keep-dominance, sensitive/TM overrides;
    FR-C10 TM losslessness — *detection only in M1, folding is M3*)
  - §8.6.1 (**Gate 1 skip-manifest approval** — decision-group / tree-directory verdict unit;
    approve/reject/defer; cross-tier resolution)
  - §10 (catalog schema — the M1 tables to create now: `tree_instances`, `objects`,
    `classifications`, `exclusions`, dedup + `v_unaccounted` views; `files` M1 columns)
  - §11 (CLI verbs) + §11.1 (concurrency/locking/pipeline) + **§11.2 (copy-avoidance — esp.
    §11.2.4 fused hash+stage pass, §11.2.1 never-stage-known, §11.2.2 never-stage-skipped)**
  - §12.1 (`sensitive/` taxonomy root), §12.4 (tree instances / bundle atomicity)
  - §15 (M1 milestone definition + gate), §16 (requirement → verification-method matrix)

### Requirements & roadmap
- `.planning/REQUIREMENTS.md` — M1 requirement text (stable IDs aligned to SPEC).
- `.planning/ROADMAP.md` §"Phase 2" — goal + 5 success criteria (the phase gate).
- `.planning/PROJECT.md` — goals G1/G2/G5/G7, DD-1..DD-12, scale envelope, out-of-scope.

### Research briefs (M1-gated open items — read before planning the relevant task)
- `research/A-tracked-or-items.md` §OR-7 — sensitive-detection recall (informs D2-06/09).
- `research/A-tracked-or-items.md` §OR-8 — Time Machine access mechanics (informs FR-S12 detection).
- `research/B2-config-seeds.md` §Q-11 (`junk.yaml` coverage), §Q-12 (`bundles.yaml` coverage),
  §Q-14 (`sensitive.yaml` beyond seeds — the D2-09 authoring task).
- `research/B4-platform-adapter.md` §Q-30 — in-scan inode-reuse `(st_dev, st_ino)` for HFS+ Time
  Machine detection.
- `research/B6-data-model.md` §Q-29 (Merkle tree_hash w/ unreadable members), §Q-31 (catalog
  snapshot mechanism on a live WAL DB — D2-21 discretion).
- `research/B7-deferred-deployment.md` §Q-34 — destination FS choice (D2-19 = APFS).
- `research/B5-performance.md` §Q-27 (catalog performance at scale, NFR-4), §Q-28 (multi-volume
  scaling, NFR-13) — the M1 perf gate (10 drives, `dupes` <30 s, ≥3 concurrent ≤1.3× slowest).
- `research/README.md` — M1 sequencing: Q-11–Q-14, OR-7, OR-8, Q-29, Q-30, Q-34.

### Config seeds
- `config/junk.yaml` (present) — FR-S6 filter list + AppleDouble sibling rule (D2-05).
- `config/bundles.yaml` (present) — FR-S7 bundle-suffix list + name+marker detection.
- `config/sensitive.yaml` — **DOES NOT EXIST; authored this phase** (D2-09).
- `config/categories.yaml`, `config/taxonomy.md` (present) — placement config, **not consumed in
  M1** (Phase 3); define the versioned-config pattern to align with.

### Prior-phase context
- `.planning/phases/01-walking-skeleton/01-CONTEXT.md` — M0 decisions. Binding here: **R-OQ1**
  (`UNIQUE(drive_id, path)`, latest-observation row, generation carried by `scans.scan_id`, NOT in
  the uniqueness key) and **R-OQ2** (full §10 `files` columns already created, M1 columns present
  as NULL — Phase 2 *extends* rather than *migrates*). Also the M0 UX ethos (plain tables + `--json`,
  live progress bars w/ non-TTY fallback, terminal-first) and DD-5/NFR-1 no-source-write posture.
</canonical_refs>

<code_context>
## Existing Code Insights

### Reusable Assets (from Phase 1, `src/diskarchiver/`)
- `catalog/db.py`, `catalog/schema.sql`, `catalog/migrations.py`, `catalog/writer.py` — WAL SQLite
  catalog, single dedicated writer thread, batched commits. M1 adds tables/views via a migration
  and reuses the writer for disposition/CAS state transitions.
- `catalog/schema.sql` — `files` table already carries M1 columns created-NULL: `tree_instance_id`,
  `bundle_root`, `companion_group`, `flags` (bitfield incl. container/sensitive-hit). `idx_files_hash`
  `(hash, drive_id, size)` present from day one — the dedup/`objects` grouping index.
- `scan/pipeline.py`, `scan/walk.py`, `scan/hasher.py`, `scan/signals.py` — the M0 reader→hash→writer
  pipeline (§11.1). The new `capture` verb (D2-10) extends this shape with a CAS-tee stage; `scan`
  itself is left untouched (D2-11). `signals.py` (MIME/EXIF/encoding) feeds Tier-1 disposition +
  sensitive filename/magic detection.
- `platform/{base,macos,linux,windows}.py` — the `Platform` interface (DD-11). M1 adds destination
  capability probes (FR-I7 preflight), APFS birthtime/atomic-rename, Time Machine layout detection.
- `commands/{register,attach,scan,status}.py` — CLI command pattern to mirror for new verbs
  `capture`, `ingest`, `preflight-dest`, `dupes`/`report`, `approve`/`reject`/`retag`, `snapshot`.
- `config.py`, `events.py`, `identity.py` — TOML config, FR-R4 event/JSONL dual-write, drive identity.

### Established Patterns
- **Extend, never migrate** the catalog (R-OQ2): create the deferred §10 tables + views, populate
  the NULL M1 columns.
- **Terminal-first UX** (M0): plain aligned tables + `--json`, live progress bars w/ non-TTY fallback,
  no `rich`/TUI dep. The directory-tree manifest (D2-16) follows this.
- **Versioned YAML config in the catalog** — `sensitive.yaml` (new) follows the `junk.yaml`/
  `bundles.yaml` pattern.
- **Dual-write events** inside the mutating transaction (FR-R4) — reuse for disposition/ingest
  lifecycle transitions (FR-D4).
- **Code-level no-source-write audit is primary** (NFR-1/DD-5) — `capture` writes only to the
  destination CAS; the source stays read-only.

### Integration Points
- The M0 catalog is the contract every M1 feature builds on. Disposition writes `classifications`
  rows (stage=`disposition`); CAS staging flips `objects.state pending→staged`; `v_unaccounted`
  (created here) is the G1 proof surface consumed at retirement (M5).
- `capture` couples the M0 scan pipeline ↔ Tier-1 disposition rules ↔ CAS ↔ `preflight-dest` —
  the largest new integration surface (D2-10/12/13).
</code_context>

<specifics>
## Specific Ideas

- **Directory-first mental model:** the user knows drives by folder ("Backup of old PC/",
  "Downloads/", "My Documents/2008/"). The review surface must let them *walk the tree* and decide
  per folder — the skip reason is secondary annotation (D2-16). This drove the whole manifest design.
- **"Entire directories are either retained or skipped. We don't need this for individual files."**
  — verbatim user simplification (D2-01). The only file-level behaviors that survive are the two
  mandatory rescues (D2-04) and invisible junk auto-filtering (D2-05).
- **User's own crypto/secret tooling** enumerated for `sensitive.yaml` coverage (D2-09) — treat this
  list as authoritative for what MUST be caught; recall-first over-flagging on top.
- **`scan` must not change** — the user shipped it in M0 and wants the fused behavior in a distinct
  `capture` verb, not bolted onto `scan` (D2-11).
</specifics>

<deferred>
## Deferred Ideas

- **`dupes`/`report` presentation format** (FR-Q2/Q3) — offered as a discussion area; user chose to
  take terminal-table + `--json` as default (Claude's Discretion). Content is SPEC-locked.
- **Tier-2 LLM disposition** of ambiguous trees, **LLM sensitive-confirmation** pass, **placement
  classification / taxonomy finalization** — Phase 3 (M2).
- **`plan`/`review`/`apply`, HTML review packs (FR-P2), collision resolution, metadata restoration,
  Time Machine *folding* materialization (FR-C10)** — Phase 4 (M3).
- **Thumbnail sidecars (FR-S10), vision classification (FR-C6), catalog subset export (FR-Q5)** —
  M2/later optional.

None of the above were scope creep during discussion — discussion stayed within M1.
</deferred>

---

*Phase: 2-Disposition, Ingest & Dedup (M1)*
*Context gathered: 2026-07-07*
