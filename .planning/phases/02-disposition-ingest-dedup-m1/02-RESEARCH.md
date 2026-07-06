# Phase 2: Disposition, Ingest & Dedup (M1) — Research

**Researched:** 2026-07-07
**Domain:** Content-addressed staging (CAS), deterministic disposition rules, SQLite-at-scale dedup, macOS bundle/Time-Machine/sensitive detection, crash-safe live-WAL snapshotting
**Confidence:** HIGH (SPEC is fully normative; the M1-gated research briefs are desk-complete; the remaining unknowns are empirical thresholds, all flagged)

<user_constraints>
## User Constraints (from CONTEXT.md)

### Locked Decisions

**Disposition — granularity & tiers (FR-C9)**
- **D2-01 (LOCKED):** Disposition decisions are made at DIRECTORY granularity, not per-file. A directory is retained or skipped as a whole. There is no per-file keep/skip decision surface.
- **D2-02:** Object disposition derives from directory decisions by keep-dominance. A unique object is `keep` if *any* directory it was sighted in (across all drives) is retained; it is `skip` only if *every* sighting sat in a skipped directory.
- **D2-03:** M1 disposition is Tier-1 deterministic rules only. Any directory no rule confidently skips defaults to `keep` (safe). Tier-2 LLM disposition deferred to M2.
- **D2-04:** Two mandatory file-level RESCUE exceptions (never skip, only keep more): (1) **Sensitive** hits force-kept individually even inside a skipped directory (FR-S11); (2) **Time Machine members** always kept even inside an otherwise-skippable tree (FR-C10/S12). These are the *only* file-level exceptions to D2-01.
- **D2-05:** Junk-pattern files (`config/junk.yaml`) are auto-filtered invisibly at the file level everywhere, dropped silently even inside retained directories, and NOT shown in the review manifest. Still catalogued (`skip:junk`) for completeness.

**Sensitive-material detection (FR-S11)**
- **D2-06:** Recall-first posture — over-flag. Any plausible match flags `sensitive`.
- **D2-07:** Detection runs in the disposition pass, single-touch (G2). Filename/path/magic signals come from M0 catalog data (no re-read). The bounded content sniff reads the *source* only while the drive is attached during the capture/ingest session — not a separate re-scan.
- **D2-08:** Tier-1 patterns only in M1. FR-S11 Tier-2 LLM-confirmation deferred to M2.
- **D2-09:** `config/sensitive.yaml` is authored this phase. Claude drafts from SPEC §8.2 seed + user's named tools; user reviews before lock. **User-named coverage to guarantee:** Electrum (`default_wallet`, `~/.electrum/wallets/*`, JSON w/ `seed_version`+`keystore`); MultiBit / MultiBit HD (`*.wallet`, `*.key`, `mbhd.wallet.aes`, `mbhd.spvchain`); Bitcoin Core/Qt (`wallet.dat`); browser-extension wallet vaults MetaMask (`nkbihfbeogaeaoehlefnkodbefgpgknn`), Rabby (`acmacodkjbdgmoleebolmdjonilkdbch`), Trust (`egjidjbpglichdcondbcbdnbeeppgdph`) — detected by extension-id path pattern + encrypted-vault JSON signature `{"data":…,"iv":…,"salt":…}` in browser-profile LevelDB (`.ldb`/`.log`); Monero CLI (`*.keys`, `<wallet>.address.txt`, 25-word mnemonic — distinct wordlist from BIP39); plaintext seeds (BIP39 12/24-word + Monero 25-word); plaintext private keys (WIF `5`/`K`/`L…`, bare/`0x` 64-hex EVM). Browser-extension vaults sit inside app-data trees that disposition would skip — the sensitive flag (D2-04) force-keeps them.

**Ingest — CAS staging & the fused pass (FR-I*, §11.2)**
- **D2-10:** Fused hash+stage is the PRIMARY path from the start, via a new `capture <slug>` verb. `capture` reads a drive once and, in that single read, hashes + catalogs + broadly tees keep candidates into the CAS (§11.2.4).
- **D2-11:** `scan <slug>` stays PURE read-only-into-catalog (M0 behavior preserved). `scan` is not overloaded and not modified.
- **D2-12:** Broad teeing — during `capture`, tee to CAS *anything not matching a skip rule*. Source stays read-only; only destination CAS is written.
- **D2-13:** Skip-manifest approval (Gate 1) gates apply/retire, NOT CAS writes. Teed objects whose final disposition is `skip` must be **auto-cleaned from CAS** and never counted as staged-keep.
- **D2-14:** The separate `ingest` pass is still required (not either/or) for: ambiguous objects that resolve to `keep` and weren't teed; deferred copies (`ingest --pending`, FR-I5); M0-already-scanned drives. `ingest` also runs the interactive skip-manifest approval (Gate 1).
- **D2-15:** Write-path verification unchanged from SPEC. Copy to `staging/objects/<b3:0-2>/<b3-hex>` via temp-name + atomic rename, fsync, re-hash from destination before marking `staged` (FR-I1/I4). Partial object never recorded as staged.

**Skip-manifest review UX (§8.6.1, Gate 1)**
- **D2-16:** The manifest is a collapsible DIRECTORY TREE, not a reason-grouped list; skip reason is a per-directory annotation; fully-uniform skip-subtrees collapse to one line, expandable to any depth; siblings sorted by impact.
- **D2-17:** The COMPLETE manifest is always available — written to a plain, greppable/diffable file per drive — never truncated to top-N. Terminal-native rendering, no HTML dependency in M1.
- **D2-18:** Approve/skip/defer per directory node, cascading to its subtree; a more-specific child decision overrides its parent's cascade. Approved while the drive is attached. Every decision is a status transition (DD-7) + an event (FR-R4).

**Destination & preflight (FR-I7/I8, NFR-10)**
- **D2-19:** Runtime destination = a single large external SSD/HDD formatted APFS, holding `staging/` + `INGEST/` + `archive/` on one filesystem (FR-I8). **APFS default is case-INSENSITIVE** — `preflight-dest` records this; matters for M3 path-collision, not for M1 hash-addressed CAS.
- **D2-20:** `preflight-dest` hard-blocks only the FATAL capability set; everything else warns-and-degrades. Fatal: cross-directory atomic rename / no EXDEV (FR-I8), basic create/rename/delete, free-space reporting. Degrade: birthtime settability, case-sensitivity, mtime granularity, path-length beyond a safe floor.
- **D2-21:** Catalog snapshot (FR-I6) fires on drive-completion (advance to `ingested`) + explicit `snapshot` command; no nightly timer.

### Claude's Discretion
- **Sensitive content-sniff bound (D2-07):** exact type gate (text/`.json`/`.txt`/`.env`/`.pem`/small binaries) + size ceiling — a tunable config parameter; tight enough to bound read cost while covering the tiny files where seeds/keys live.
- **Catalog snapshot mechanism (D2-21, Q-31):** SQLite Online Backup API vs `VACUUM INTO` — researcher call (see finding below: Backup API into local temp).
- **`dupes`/`report` presentation (FR-Q2/Q3):** content SPEC-locked. Default to terminal table + `--json` matching M0 status ethos; optional HTML is stretch (FR-R3).
- **Bulk-approval affordances (D2-18):** whole-subtree / whole-drive bulk actions and confidence-band shortcuts — planner call.
- **Fused-pass eligibility mechanics, bounded write pool, per-drive concurrency** — per SPEC §11.1; planner/researcher tuning.
- **Exact new schema (M1):** create the deferred SPEC §10 tables — `tree_instances`, `objects`, `classifications`, `exclusions`, and dedup + `v_unaccounted` views; populate M1 `files` columns (`tree_instance_id`, `bundle_root`, `companion_group`, `flags` bits). Follow SPEC §10 exactly; extend, never migrate (R-OQ2).

### Deferred Ideas (OUT OF SCOPE)
- **Tier-2 LLM disposition** of ambiguous trees, **LLM sensitive-confirmation** pass, **placement classification / taxonomy finalization** — Phase 3 (M2).
- **`plan`/`review`/`apply`, HTML review packs (FR-P2), collision resolution, metadata restoration, Time Machine *folding* materialization (FR-C10)** — Phase 4 (M3).
- **Thumbnail sidecars (FR-S10), vision classification (FR-C6), catalog subset export (FR-Q5)** — M2/later.
- **`dupes`/`report` HTML format** — user chose terminal-table + `--json` default. Content SPEC-locked.
</user_constraints>

<phase_requirements>
## Phase Requirements

| ID | Description | Research Support |
|----|-------------|------------------|
| FR-D4 | Track drive lifecycle (registered→scanned→classified→ingested) + device lifecycle, timestamped event-log transitions | Reuse M0 `events` dual-write (FR-R2 pattern); status transitions on `drives.status`; §8.6.1 status transitions + FR-R4 event per decision |
| FR-S6 | Junk filter — catalogued but auto `skip:junk` | `junk.yaml` present; path-pattern-within-tree engine; AppleDouble sibling rule; Q-11 additions (NAS/cloud/optical families) |
| FR-S7 | macOS bundle detection — bundle as unit + members, atomic | `bundles.yaml` present; `is_dir` rule; name+marker detection; §12.4 tree_instances rows; Q-12 additions |
| FR-S8 | Container detection (zip/dmg/iso/mbox/PST) — `container=true` + cheap member listing | Magic-byte `kind=='archive'` already set in M0; zip central-directory listing cheap (stdlib `zipfile`); tar requires full scan (skip); OR-3 |
| FR-S9 | Per-scan summary (files, bytes, errors, novelty %, throughput) | Derive from committed `files`/`scans` rows + `v_drive_novelty`; matches M0 `scans.files_seen/bytes_hashed/errors` |
| FR-S11 | Sensitive detection → force keep + `sensitive/` | OR-7 + Q-14: `sensitive.yaml` layered structure; BIP39 checksum; entropy loose thresholds; magic bytes (BDB/KDBX/JKS); LevelDB vault signature |
| FR-S12 | Time Machine detection (HFS+ + APFS) → protected `tree_instances` | OR-8 + Q-30: HFS+ dir-hardlink `(st_dev,st_ino)` seen-set; APFS `diskutil apfs listSnapshots` + `mount_apfs -s`; macOS-attach-only |
| FR-I1 | `ingest` copies keep+pending objects to CAS, fsync + re-hash-from-dest before `staged` | §10.3 CAS layout; temp+atomic-rename protocol; D2-15 |
| FR-I2 | Ingest covers exactly the keep set; skip never staged | keep-dominance object query; `objects.state` gating; D2-13 auto-clean |
| FR-I3 | Content leaves CAS only via verified `apply` rename; `cleanup` gated | `apply` is M3; M1 needs the `cleanup` path for teed-then-skipped orphans (D2-13) |
| FR-I4 | Interrupted copies detected (temp+atomic rename), restarted; partial never `staged` | temp-name in same dir + `os.replace`; D2-15 |
| FR-I5 | Graceful degrade when dest absent; `ingest --pending` completes deferred copies | §11.1 deferred queue = catalog query, no extra state |
| FR-I6 | Catalog snapshot copied to destination | Q-31: `Connection.backup()` → local temp → `integrity_check` → atomic-rename to dest; D2-21 triggers |
| FR-I7 | `preflight-dest` validates NFR-10 capability set incl. cross-dir atomic rename | Q-34/D2-19/D2-20 fatal-vs-degrade split; concrete probes below |
| FR-I8 | CAS co-location — staging/INGEST/archive one FS; refuse if rename probe failed | EXDEV probe; single APFS volume (D2-19) |
| FR-Q1 | Unique objects + full location sets first-class queryable | `objects` table + `v_object_locations` view over `files` grouped by hash |
| FR-Q2 | `dupes` — dup factor overall/per-drive, largest groups, per-drive novelty (<30s @ 10 drives) | Q-27: `idx_files_hash(hash,drive_id,size)` covering index ALREADY present; GROUP BY streams off index |
| FR-Q3 | Same-content-diff-name + same-name-diff-content SQL views | `v_dupes` + two report views over `files` |
| FR-C9 | Disposition stage — per-object keep/skip:<reason>, keep dominates, sensitive/TM override | §8.5 reason vocab; D2-02 keep-dominance in SQL; classifications rows stage='disposition' |
| FR-R4 | Event log timestamps for all lifecycle transitions | M0 `events` dual-write reuse |
| NFR-4 | Catalog performant @ 10M rows/4M objects; hash lookup <1ms; `dupes` <30s | Q-27: near-certain PASS with declared indexes; `ANALYZE` after bulk ingest |
| NFR-5 | Crash-safe catalog — WAL + snapshot; ≤1 day loss, never staged content | Q-31: Backup-API local-temp + verify + rotate |
| NFR-10 | Destination FS agnosticism — capability-probed, never assumed | FR-I7 probes; DD-9 catalog authoritative |
| NFR-13 | Multi-volume parallelism — N volumes = N pipelines, ≤1.3× slowest | Q-28: single writer thread (30× headroom); bounded dest-write pool sized to dest bandwidth |
</phase_requirements>

## Summary

M1 is the phase where the read-only M0 catalog becomes a *decision-and-staging* engine. Three new capability clusters land: (1) **Tier-1 disposition** — deterministic directory-granularity keep/skip rules driven by three versioned YAML configs (`junk.yaml`, `bundles.yaml`, and the newly-authored `sensitive.yaml`), with two absolute file-level rescue overrides (sensitive, Time Machine); (2) **content-addressed staging** — a new `capture` verb that fuses hashing with a broad tee into the CAS in one source read (§11.2.4), plus a separate `ingest` pass for the non-fused cases, both writing through a temp+atomic-rename+fsync+re-hash protocol; and (3) **cross-drive dedup + reporting** — an `objects` table and a family of SQL views (`v_object_locations`, `v_dupes`, `v_drive_novelty`, `v_unaccounted`) answering the `dupes`/`report` verbs at the 10M-row scale envelope. Everything is glued by the M0 single-writer catalog and the FR-R4 event trail.

The domain is unusually well-specified: SPEC.md §8–§12 is normative and the `research/` briefs (Q-11/12/14, Q-27/28, Q-29/30/31, OR-7/8) are desk-complete with primary-source citations. **No new external Python packages are required** — every M1 capability is buildable on the locked §7.2 stack (stdlib `sqlite3`, `zipfile`, `hashlib`-free BLAKE3 via the existing `blake3` dep, `os`/`struct` for magic bytes, plus an embedded BIP39 wordlist as data). This keeps the phase's supply-chain surface at zero-new-dependencies.

The two highest-risk surfaces are (a) **HFS+ Time Machine inode-reuse** (Q-30) — get the `(st_dev,st_ino)` directory-hardlink seen-set wrong and a 2 TB TM disk "reads like 20 TB" (G-18a), blowing the throughput gate; and (b) **the fused-pass ↔ Gate-1 reconciliation** (D2-13) — teeing bytes to CAS *before* skip approval is safe only if teed-then-skipped objects are reliably auto-cleaned and never counted as staged. Both are correctness problems with clear, cited designs below.

**Primary recommendation:** Build M1 in dependency order — (1) schema migration creating all remaining §10 tables/views up-front (extend-never-migrate); (2) the disposition rule engine + `sensitive.yaml` authoring + bundle/TM/container detection feeding `tree_instances` and `flags`; (3) `preflight-dest`; (4) the CAS write protocol and `capture`/`ingest` verbs (fused tee + separate pass); (5) the skip-manifest tree UX + approve/reject/defer; (6) dedup views + `dupes`/`report`; (7) the FR-I6 snapshot. Validate the two perf gates (`dupes` <30s, ≤1.3× 3-drive) and the crash-safety gates with synthetic corpora before the real 10-drive run.

## Architectural Responsibility Map

| Capability | Primary Tier | Secondary Tier | Rationale |
|------------|-------------|----------------|-----------|
| Disposition rule evaluation (junk/bundle/TM/sensitive/skip-reason) | Core (pure Python, config-driven) | — | Deterministic; must be unit-testable with no OS/drive; operates on catalog rows + YAML |
| Directory-granularity → object keep-dominance | Catalog (SQL) | Core | Composition is a set query over `files`→`objects`; SQL is the natural home |
| macOS bundle `is_dir` detection | Core | Platform (dir-stat) | Suffix+is_dir is portable logic; only the stat is OS-touching |
| Time Machine HFS+ inode-reuse walk | Platform (macOS) | Core (seen-set) | `st_dev`/`st_ino`/`st_nlink` semantics + `.HFS+ Private Directory Data` are OS-specific (DD-11) |
| Time Machine APFS snapshot mount/enumerate | Platform (macOS) | — | `diskutil apfs listSnapshots` + `mount_apfs -s` are macOS-only; root+FDA |
| Sensitive bounded content-sniff | Core | Platform (read) | Regex/entropy/BIP39 are pure; only the bounded source read is I/O |
| CAS write (temp+rename+fsync+re-hash) | Core | Platform (fsync/rename capability) | Protocol is portable; FR-I7 probes the destination's rename/fsync capability |
| `preflight-dest` capability probes | Platform | Core (verdict) | Each probe is an OS syscall against the mount; the fatal-vs-degrade verdict is core |
| Dedup / novelty / unaccounted queries | Catalog (SQL views) | — | Pure SQL over indexed `files`/`objects` |
| Skip-manifest tree render + approve/reject/defer | Core (terminal UX) | Catalog (status writes) | Terminal-first (M0 ethos); decisions are classification-row status transitions + events |
| Catalog snapshot (live WAL) | Core (`Connection.backup()`) | Platform (dest copy) | SQLite machinery runs local; only the finished file crosses to the destination |
| Multi-volume concurrency | Core (single writer + bounded pools) | — | One writer thread + bounded dest-write pool; §11.1 execution model |

## Project Constraints (from CLAUDE.md)

- **GSD workflow enforcement:** all file edits go through a GSD command; no direct repo edits outside the workflow unless the user asks to bypass.
- **Locked tech stack (§7.2):** Python 3.13 (via `uv`; system is 3.11.6 — build/run under uv 3.13), `blake3`, `exiftool`/PyExifTool, `puremagic`, `click`, stdlib `sqlite3` (WAL, raw SQL, **no ORM**), `watchdog` (M6 only — not needed M1), smartmontools, `ThreadPoolExecutor`, pytest+ruff. External binaries: `exiftool`, `smartctl`. **Do not introduce new heavy deps without flagging.**
- **Platform:** macOS (Apple Silicon) primary + fully supported v1; Linux/Windows adapters structurally present, CI-tested where possible. All OS-specifics behind the one `Platform` interface (DD-11, `platform/base.py`).
- **Destination:** a plain mounted directory supplied at runtime — no storage hardware/topology/FS feature assumed (DD-9, NFR-10). One structural requirement: `staging/`/`INGEST/`/`archive/` share one filesystem (atomic rename, never a second copy — DD-3, FR-I8). Integrity carried entirely by tool-level BLAKE3 hashing.
- **Safety:** no code path writes to a source drive; mounted read-only where OS allows; all destructive-adjacent decisions explicit, reviewed, reversible until physical decommissioning (NFR-1, DD-5, G5). `capture` writes ONLY to the destination CAS.
- **Scale envelope:** ≤50 drives, ≤100 TB raw, ≤50M raw files, ≤20M unique; design margins 2× (benchmark at 10M files / 4M objects). Interruption tolerated everywhere (NFR-2).
- **Ruff config:** line-length 100, target py313, lint select E/F/I/UP/B.
- **Parameterized SQL only** (established in M0 pipeline): never string-interpolate paths/hashes/EXIF into SQL (ASVS V5).

## Standard Stack

### Core (all already present — no installs required)
| Library | Version (verified) | Purpose | Why Standard |
|---------|--------------------|---------|--------------|
| `blake3` | 1.0.9+ (in `pyproject.toml`) | BLAKE3-256 content hashing + `derive_key` for sentinel construction | DD-4 lock; releases GIL; multithreaded for >8 MiB files |
| stdlib `sqlite3` | Python 3.13 stdlib | Catalog: WAL, raw SQL, Online Backup API (`Connection.backup()`), `VACUUM INTO` | DD-1 lock; no ORM |
| stdlib `zipfile` | Python 3.13 stdlib | FR-S8 zip central-directory member listing (cheap, ZIP64-safe) | OR-3: zip listing is central-directory-only, no full scan |
| stdlib `os` / `os.scandir` / `os.stat` | Python 3.13 stdlib | `(st_dev, st_ino, st_nlink)` for TM inode-reuse; `os.replace` atomic rename; `os.fsync` | Q-30 hardlink dedup key; FR-I4 protocol |
| stdlib `struct` / byte compares | Python 3.13 stdlib | Magic-byte detection (BDB `0x00053162`, KDBX `0x9AA2D903`, JKS `0xFEEDFEED`) | Q-14 renamed-wallet detection |
| stdlib `math` / `collections.Counter` | Python 3.13 stdlib | Shannon-entropy scoring for `.env`/encrypted-container heuristics | OR-7 entropy layer |
| `puremagic` | 2.0+ (in `pyproject.toml`) | MIME/type sniff (already wired in `scan/signals.py`); MIME-wins-on-conflict arbitration | FR-S5 / FR-C2 |
| `pyexiftool` | 0.5.6+ (in `pyproject.toml`) | Already wired for EXIF; not new in M1 | FR-S5 |
| `click` | 8.1+ (in `pyproject.toml`) | New verbs `capture`/`ingest`/`preflight-dest`/`dupes`/`report`/`approve`/`reject`/`snapshot` | M0 command pattern |

### Supporting (data assets, not packages)
| Asset | Purpose | When to Use |
|-------|---------|-------------|
| BIP39 English wordlist (2048 words) | Seed-phrase run detection + checksum validation | Embed as a data file/module constant (public-domain list); NOT a pip dependency |
| Monero 25-word mnemonic wordlist (1626 words) | Monero seed detection (distinct from BIP39) | Embed as data (user-named coverage, D2-09) |
| `config/sensitive.yaml` (authored this phase) | Layered sensitive rules | Follows `junk.yaml`/`bundles.yaml` versioned-in-catalog pattern |

### Alternatives Considered
| Instead of | Could Use | Tradeoff |
|------------|-----------|----------|
| In-house BIP39/entropy detector | `trufflehog` / `gitleaks` binaries | Research (OR-7) confirms these as *reference* tools; shelling out adds an external-binary dependency and their verification/network features are unwanted. In-house BIP39-checksum + loose-entropy is trivial and keeps zero new deps. **Do not add.** |
| `Connection.backup()` (Online Backup API) | `VACUUM INTO` | Q-31: Backup API is primary (byte-faithful, restartable, no full rewrite); `VACUUM INTO` is the fallback only if the hot writer starves the backup (smaller artifact, longer read-lock) |
| stdlib `zipfile` central-dir listing | `libarchive`/`patool` | OR-3: only zip listing is cheap (central directory); tar needs full scan; keep it stdlib-zip-only, record `container=true` for the rest without enumerating |
| stdlib `sqlite3` | APSW | Q-27/Q-28: escalate ONLY if profiling demands; the perf gates are near-certain PASS on stdlib with the declared indexes. **Do not pre-optimize.** |
| YAML config parsing | (need a YAML parser) | **FLAG:** `junk.yaml`/`bundles.yaml` already exist but `pyproject.toml` lists no YAML lib. Verify how M0 reads them (see Open Question OQ-1) — if a parser is needed, `PyYAML` is the ecosystem standard but must pass the legitimacy gate before adding. |

**Installation:** No new packages for the core capabilities. If a YAML parser is confirmed missing (OQ-1), that is the *only* candidate install and must be gated.

**Version verification (run at plan time):**
```bash
uv pip show blake3 puremagic pyexiftool click        # confirm installed versions
python3 -c "import sqlite3; print(sqlite3.sqlite_version)"   # confirm SQLite >= 3.27 for VACUUM INTO / backup()
grep -rn "yaml\|YAML" src/diskarchiver/config.py      # OQ-1: how are the YAMLs parsed today?
```

## Package Legitimacy Audit

> This phase introduces **no new external packages** for its core capabilities. slopcheck was not run because there is nothing new to install. All runtime dependencies (`blake3`, `puremagic`, `pyexiftool`, `click`) are pre-existing, pinned in `pyproject.toml`, and were vetted in Phase 1.

| Package | Registry | Age | Downloads | Source Repo | slopcheck | Disposition |
|---------|----------|-----|-----------|-------------|-----------|-------------|
| blake3 | PyPI | pre-existing | high | github.com/oconnor663/blake3-py | n/a (not new) | Already approved (Phase 1) |
| puremagic | PyPI | pre-existing | high | github.com/cdgriffith/puremagic | n/a (not new) | Already approved (Phase 1) |
| pyexiftool | PyPI | pre-existing | high | github.com/sylikc/pyexiftool | n/a (not new) | Already approved (Phase 1) |
| click | PyPI | pre-existing | very high | github.com/pallets/click | n/a (not new) | Already approved (Phase 1) |
| **PyYAML** *(only if OQ-1 confirms a parser is missing)* | PyPI | [verify] | very high | github.com/yaml/pyyaml | **[ASSUMED — planner must gate]** | Add ONLY if config.py has no YAML parse path; gate behind `checkpoint:human-verify` + slopcheck before install |

**Packages removed due to slopcheck [SLOP] verdict:** none.
**Packages flagged as suspicious [SUS]:** none.

*If OQ-1 resolves to "a YAML parser must be added," the planner must insert a `checkpoint:human-verify` task running `slopcheck install pyyaml --json` and `pip index versions pyyaml` before the install, per the legitimacy gate.*

## Architecture Patterns

### System Architecture Diagram — the `capture` fused pass (primary path, D2-10)

```
                         config: junk.yaml / bundles.yaml / sensitive.yaml (versioned in catalog)
                                              │ (loaded once per run)
                                              ▼
  source drive (RO) ──► walk (byte-lex) ──► per-entry ──► [Tier-1 skip-rule match?]
  (os.scandir,                              │                    │           │
   TM inode-reuse                           │              yes(skip rule)  no / ambiguous
   seen-set for HFS+)                       │                    │           │
                                            ▼                    │           ▼
                                     BLAKE3 hash read ───────────┼──► TEE bytes → staging/tmp/<uuid>
                                     (global hash pool)          │           │  (broad tee, D2-12)
                                            │                    │           ▼
                                            ▼                    │     on hash complete:
                             signals (mime/kind/exif, FR-S5)     │       hash known? ──yes──► discard tmp
                                            │                    │           │ no
                                            ▼                    │           ▼
                             sensitive sniff (bounded, D2-07)    │     os.replace → staging/objects/<b3:0-2>/<b3>
                                            │                    │       fsync + re-hash-from-dest (FR-I1)
                                            ▼                    ▼           │
                             ┌──────────────────────────────────────────────┴────┐
                             │        single CatalogWriter (§11.1, one thread)     │
                             │  files row (+ flags/tree_instance_id/bundle_root)   │
                             │  objects row (state: pending→staged)                │
                             │  classifications row (stage=disposition)            │
                             │  tree_instances row (bundle/TM/album)               │
                             │  events row (FR-R4)                                 │
                             └─────────────────────────────────────────────────────┘
                                              │
                                              ▼  (later, while attached)
                       Gate 1 skip-manifest approval (directory tree UX, D2-16)
                         approve → skips become retirement-relevant (v_unaccounted)
                         teed-then-skipped objects → CAS auto-clean (D2-13), never counted staged
```

### Recommended module structure (extends M0 `src/diskarchiver/`)
```
src/diskarchiver/
├── catalog/
│   ├── schema.sql            # EXTEND: append M1 tables/views (or a schema_m1.sql applied by migration 002)
│   └── migrations.py         # ADD migration 002: create objects/tree_instances/classifications/exclusions/plans/plan_items + views
├── disposition/              # NEW — pure, config-driven Tier-1 engine
│   ├── rules.py              # junk (path-pattern-in-tree), skip-reason vocabulary, keep-dominance composer
│   ├── junk.py               # AppleDouble sibling rule, backup-tree marker detection
│   ├── bundles.py            # is_dir bundle detection + name+marker; feeds tree_instances
│   ├── containers.py         # FR-S8 zip central-dir listing; container=true flag
│   ├── sensitive.py          # sensitive.yaml engine: filename/path/magic/regex/entropy/BIP39
│   └── manifest.py           # skip-manifest directory-tree render + file writer (D2-16/17)
├── cas/                      # NEW — content-addressed staging
│   ├── store.py              # path layout <b3:0-2>/<b3>; temp+rename+fsync+re-hash (FR-I1/I4)
│   ├── tee.py                # fused-pass tee during hash read (§11.2.4)
│   └── cleanup.py            # teed-then-skipped orphan cleanup (D2-13); cleanup gate (FR-I3)
├── dedup/                    # NEW — query layer
│   └── reports.py            # dupes/report over v_dupes/v_drive_novelty/v_object_locations
├── snapshot.py               # NEW — FR-I6 Connection.backup() → local temp → verify → atomic-rename to dest
├── platform/
│   ├── base.py               # ADD: preflight probes, birthtime set, TM layout detect, apfs snapshot mount
│   └── macos.py              # implement TM HFS+ dir-hardlink + APFS mount_apfs
├── scan/
│   ├── pipeline.py           # scan_drive UNCHANGED (D2-11); capture is a NEW sibling pipeline
│   └── capture.py            # NEW: scan_drive shape + tee stage
└── commands/                 # NEW verbs: capture, ingest, preflight_dest, dupes, report, approve, reject, snapshot
```

### Pattern 1: Directory-granularity disposition → object keep-dominance (D2-01/D2-02, FR-C9)
**What:** Directories carry the decision; objects derive it. A directory decision is a Tier-1 rule verdict (skip:<reason>) or a human Gate-1 verdict; an object is `keep` if ANY sighting's directory is retained.
**When to use:** the whole disposition stage.
**Example (keep-dominance composed in SQL):**
```sql
-- Source: SPEC §8.5 (keep dominates) + D2-02 (directory verdicts compose up)
-- An object is skip ONLY if every sighting sits under a skipped directory AND
-- it is neither sensitive nor a TM member (D2-04 absolute overrides).
-- 'dir_verdict(path)' is materialized per drive from the Tier-1 rules + Gate-1 decisions.
WITH sighting_verdict AS (
  SELECT f.hash, f.id AS file_id,
         CASE WHEN o.sensitive = 1 THEN 'keep'
              WHEN f.tree_instance_id IN (SELECT id FROM tree_instances
                                          WHERE kind = 'backup:time-machine') THEN 'keep'
              ELSE dv.verdict END AS verdict     -- dv = per-directory decision table/CTE
  FROM files f
  JOIN objects o ON o.hash = f.hash
  LEFT JOIN dir_decisions dv ON dv.drive_id = f.drive_id AND dv.dir = /* parent dir of f.path */
)
SELECT hash,
       CASE WHEN SUM(verdict = 'keep') > 0 THEN 'keep' ELSE 'skip' END AS object_disposition
FROM sighting_verdict GROUP BY hash;
```
**Note:** the concrete `dir_decisions` representation (a table populated from Tier-1 rule hits + Gate-1 approve/reject rows, with child-overrides-parent cascade per D2-18) is the planner's to design; the §8.6.1 "decision group" is the unit that maps to one Tier-1 rule hit-set or one directory node.

### Pattern 2: CAS write-path verification (FR-I1/I4, D2-15)
**What:** never record a partial object as staged.
```python
# Source: SPEC §10.3 + FR-I1/I4 + Q-31 atomic-rename discipline
def stage_object(src_path: str, staging_root: str, expected_hash: bytes) -> None:
    b3 = expected_hash.hex()
    final_dir = os.path.join(staging_root, "objects", b3[:2])
    os.makedirs(final_dir, exist_ok=True)
    final = os.path.join(final_dir, b3)
    if os.path.exists(final):                       # never-stage-known (§11.2.1)
        return
    tmp = os.path.join(final_dir, f".tmp-{uuid4().hex}")   # temp in SAME dir → rename is same-FS
    with open(tmp, "wb") as out:
        # copy bytes from src (or from the fused tee buffer)
        _copy(src_path, out)
        out.flush()
        os.fsync(out.fileno())                       # durability before rename
    # re-hash FROM THE DESTINATION before rename-to-final (write-path verification)
    if blake3_file(tmp) != expected_hash:
        os.unlink(tmp)
        raise IntegrityError(...)                     # partial/torn: never staged
    os.replace(tmp, final)                            # atomic; crash leaves tmp or final, never partial-final
    # mark objects.state = 'staged', staged_at = now  (in the single writer txn)
```

### Pattern 3: HFS+ Time Machine intra-scan inode-reuse (Q-30, OR-8, G-18a)
**What:** reuse an already-seen inode's hash instead of re-reading; walk directory hardlinks once.
```python
# Source: Q-30/OR-8 research findings (rsync/tar dedup key; .HFS+ Private Directory Data)
seen: dict[tuple[int, int], bytes] = {}   # (st_dev, st_ino) -> hash ; per-scan only, never persisted across attach
def visit(entry):
    st = os.lstat(entry.path)
    key = (st.st_dev, st.st_ino)
    if key in seen:
        write_files_row(entry, hash=seen[key], flags=FLAG_HARDLINK_DUP)  # row per path, NO re-read
        return                                   # do NOT re-descend a repeat dir inode (loop-safe)
    if stat.S_ISDIR(st.st_mode) and st.st_nlink > 1:   # HFS+ dir-hardlink tell
        ... descend once, record inode in seen ...
    else:
        h = blake3_file(entry.path); seen[key] = h; write_files_row(entry, hash=h)
```
- Route by FR-S12 variant: **HFS+ `Backups.backupdb`** → this inode-reuse path. **APFS TM** → `sudo diskutil apfs listSnapshots <disk>` + `mount_apfs -s <snap> <vol> <mnt>` (root + Full Disk Access), then scan each snapshot normally (clones have distinct inodes → rely on CAS/BLAKE3 dedup, NOT inode-reuse).
- **macOS-attach-only** (NG7): Linux `hfsprogs`/`apfs-fuse` and Windows Paragon/MacDrive do NOT walk TM correctly. `preflight`/attach should warn if a TM disk is seen on a non-macOS host.
- On resume (kill -9), rebuild `seen` from committed rows for the current scan where `hash IS NOT NULL` (with recorded dev/ino).
- **M1 scope = detection + force-keep only.** Record one `tree_instances` row per (machine, snapshot) with `kind='backup:time-machine'`; the FR-C10 fold is M3.

### Pattern 4: Merkle tree_hash with unreadable members (Q-29)
**What:** a NULL-hash (errored) member must not silently change tree identity.
- Fold `(relpath, member_hash)` sorted by relpath; for an errored member use a reserved **domain-separated sentinel** (e.g. `blake3.derive_key("diskarchiver tree-member-unreadable v1", errno_bytes)`) so it can never equal a real content hash and hard-vs-partial errors are distinguishable.
- Always fold the errored member's `relpath` (error *location* is part of identity).
- **Add `tree_instances.incomplete INTEGER NOT NULL DEFAULT 0`** (set to 1 if any member is a sentinel); the planner MUST refuse to treat an `incomplete=1` tree as a cross-drive dedup match until errors resolve/waive. Errored members stay in `member_count`/`total_bytes`.

### Pattern 5: Catalog snapshot of a live WAL DB (Q-31, FR-I6, NFR-5)
```python
# Source: Q-31 (sqlite.org/backup.html, sqlite.org/lang_vacuum.html)
def snapshot_catalog(live_conn, dest_dir):
    local_tmp = local_temp_path()                    # SQLite machinery runs on LOCAL storage (G-15)
    with sqlite3.connect(local_tmp) as bkp:
        live_conn.backup(bkp, pages=1000, sleep=0.05)  # from a dedicated READ connection; batches; restart-tolerant
    with sqlite3.connect(local_tmp) as chk:
        assert chk.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        chk.execute("SELECT count(*) FROM files")     # representative query
    tmp_dest = os.path.join(dest_dir, ".catalog.sqlite.tmp")
    shutil.copyfile(local_tmp, tmp_dest)
    os.replace(tmp_dest, os.path.join(dest_dir, "catalog.sqlite"))  # atomic; rotate keeping N, never drop last-good first
```
Fallback to `VACUUM INTO 'local_tmp'` if the hot writer starves `backup()` at scale. Triggers per D2-21: on drive advance to `ingested` + explicit `snapshot` verb.

### Anti-Patterns to Avoid
- **Overloading `scan`.** D2-11 is explicit: `scan` stays pure RO-into-catalog. `capture` is a NEW verb/pipeline. Do not add a `--stage` flag to `scan`.
- **Blanket path-name junk skipping.** G-11: junk rules only fire by *path-pattern within a recognized system/backup tree* (≥2 `backup_root_markers`), never by name/extension alone outside a detected tree. A `Documents/` buried in an ad-hoc backup must never be blanket-skipped.
- **Counting teed-then-skipped objects as staged.** D2-13: they must be auto-cleaned from CAS and excluded from the keep tally.
- **Persisting `(st_dev,st_ino)` across attaches.** Inode numbers are recycled after delete and unstable across USB replug (G-1/G-14). The seen-set is strictly per-scan.
- **Opening a second write connection per pipeline.** Q-28: all pipelines share ONE `CatalogWriter` thread; a second writer causes `SQLITE_BUSY` storms and throughput collapse. (M0 already enforces this — preserve it.)
- **Running `backup()`/`VACUUM` against the destination FS.** G-15: produce the snapshot locally, copy the finished single file.
- **Recursing into `.sparsebundle` / detected bundles as loose files.** G-8: record as one `tree_instances` unit + members; never shred.

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| Live-WAL consistent snapshot | Custom `cp` of `.sqlite`+`-wal`+`-shm` | `sqlite3.Connection.backup()` | A naive copy of a WAL DB captures a torn/inconsistent file; the API is transactionally consistent and sidecar-free (Q-31) |
| Atomic object publish | Write-in-place + flag | temp-in-same-dir + `os.fsync` + `os.replace` | POSIX rename is atomic same-FS; crash leaves tmp or final, never a partial-final (FR-I4) |
| Zip member listing | Full decompress/scan | stdlib `zipfile` central-directory read | Central dir is O(entries), works on encrypted/ZIP64; tar would need a full scan (OR-3) |
| Hardlink dedup | mtime/size heuristics | `(st_dev, st_ino)` seen-set | The universal, exact dedup key used by rsync/tar/du (Q-30) |
| Secret detection | A homegrown regex zoo from scratch | Layered `sensitive.yaml` (filename/path/magic/regex/entropy/BIP39-checksum) mirroring gitleaks/trufflehog rule shape | The rule *families* and entropy thresholds are well-characterized (OR-7); reuse the calibration, not the binaries |
| BIP39 validation | Fuzzy word matching | Exact 2048-word list + SHA-256 checksum on the final word | Checksum collapses incidental-English false positives to ~0 for valid phrases (OR-7) |
| SQLite scale tuning | Sharding/partitioning | Declared indexes + `ANALYZE` after bulk ingest | 10M/4M is small for SQLite; the covering `idx_files_hash(hash,drive_id,size)` already exists (Q-27) |
| Multi-writer concurrency | Per-drive write connections | The single `CatalogWriter` (M0) | SQLite has exactly one global writer; the single-thread queue is the textbook mitigation (Q-28) |

**Key insight:** M1's genuinely novel logic is *disposition policy* and the *fused-pass reconciliation* — everything mechanical (snapshotting, atomic publish, dedup keys, zip listing) has a correct stdlib/established primitive that must be reused rather than reinvented, because each hand-rolled version has a silent-corruption failure mode this project cannot afford (G1).

## Common Pitfalls

### Pitfall 1: HFS+ Time Machine read amplification (G-18a)
**What goes wrong:** a naive walk reads shared bytes once per snapshot — a 2 TB TM disk "reads like 20 TB," blowing the M1 throughput gate and inflating `files` by tens of millions of rows.
**Why:** HFS+ implements TM via directory hardlinks (`.HFS+ Private Directory Data`); every snapshot looks like a full tree.
**How to avoid:** the Pattern-3 `(st_dev,st_ino)` seen-set + single-visit-per-dir-inode walk; reuse hash, flag `hardlink-dup`, no re-read.
**Warning signs:** bytes-hashed for a TM drive ≫ its used capacity; row count for one drive in the millions.

### Pitfall 2: The fused pass writes CAS bytes before Gate-1 approval (D2-13)
**What goes wrong:** broad teeing stages bytes for objects that later resolve to `skip`; if not cleaned they inflate the keep tally and waste destination space, and if counted, retirement proofs are wrong.
**Why:** §8.6.1 says "approval before copying begins," but D2-10/D2-12 tee *before* approval — a deliberate reconciliation.
**How to avoid:** track teed objects; when final disposition is `skip`, auto-clean the CAS object (`cas/cleanup.py`) and never count it as staged-keep; `objects.state` gating (only `keep` objects count).
**Warning signs:** `staging/objects/` size > sum of keep-object sizes; `v_unaccounted` mismatches.

### Pitfall 3: Junk rule condemns user data (G-11 tail risk)
**What goes wrong:** a blanket `Windows/` or `venv/` skip applied outside a recognized tree destroys the only copy of someone's `Documents/`.
**Why:** junk is "a value judgement with tail risk."
**How to avoid:** `junk_in_os_backup_tree_only` gated on ≥2 `backup_root_markers`; move `venv/`/`vendor/bundle/` under a tree-scoped condition (Q-11); everything stays catalogued and reviewable; the two absolute carve-outs (sensitive, TM) never skip.
**Warning signs:** a skip manifest with document-bearing subtrees under a skipped node.

### Pitfall 4: Sensitive false negative = permanent loss (OR-7 asymmetry)
**What goes wrong:** a renamed `wallet.dat` or a seed phrase in a `.txt` is missed, skipped, and lost at retirement — irrecoverable.
**Why:** seed patterns miss renamed/embedded secrets; recall matters far more than precision.
**How to avoid:** recall-first over-flagging (D2-06); magic-byte detection for renamed wallets (BDB/KDBX/JKS); BIP39-checksum + Monero-wordlist runs in prose; loose entropy floors (≈3.5 b64 / 2.5 hex); browser-extension LevelDB vault signature. False positives land harmlessly in `sensitive/`.
**Warning signs:** a labelled-corpus recall <100% on knowns (the non-negotiable Q-14 bar).

### Pitfall 5: `v_unaccounted` full-scans at 10M rows (Q-27)
**What goes wrong:** the retirement-gate view scans instead of using indexes; retirement of 50 drives takes hours.
**Why:** the three `NOT EXISTS` branches + the `path GLOB` branch are index-hostile without declared indexes.
**How to avoid:** create every SPEC §10 index in the M1 migration (`idx_classifications_lookup`, `idx_plan_items_hash`, `idx_plan_items_tree`, `idx_scans_drive_status`); anchor path-pattern exclusions to prefixes (range predicate); run `ANALYZE`/`PRAGMA optimize` after bulk ingest; verify each branch with `EXPLAIN QUERY PLAN` showing `USING INDEX`.
**Warning signs:** `EXPLAIN QUERY PLAN` shows `SCAN files`; `dupes` or `verify-drive` slow.

### Pitfall 6: APFS case-insensitivity surprises (D2-19)
**What goes wrong:** assuming a case-sensitive destination.
**Why:** APFS default is case-INSENSITIVE.
**How to avoid:** M1 CAS is hash-addressed (lowercase hex), so case-insensitivity is harmless *for M1*; `preflight-dest` records the behavior for M3 path-collision. Do not rely on case to distinguish CAS paths.
**Warning signs:** none in M1 (flagged for M3).

### Pitfall 7: `v_unaccounted` references `plan_items` which is an M3 table
**What goes wrong:** the view fails to compile if `plan_items`/`plans` don't exist.
**Why:** the SPEC §10 `v_unaccounted` definition joins `plan_items` (M3) even though M1 only populates `objects`/`classifications`/`exclusions`.
**How to avoid:** create ALL remaining §10 tables (`objects`, `tree_instances`, `classifications`, `exclusions`, `plans`, `plan_items`) empty in the M1 migration — matching the M0 precedent of creating all `files` columns up front (R-OQ2, extend-never-migrate). The view then compiles and returns correct results (empty `plan_items` → the "verified in archive" branch simply never matches, which is correct pre-M3).
**Warning signs:** "no such table: plan_items" at view creation.

## Code Examples

### FR-I8 EXDEV / cross-directory atomic-rename probe (fatal capability)
```python
# Source: FR-I7/I8 + Q-34; the ONE hard-block probe (D2-20)
def probe_cross_dir_rename(dest_root: str) -> bool:
    a = os.path.join(dest_root, "staging"); b = os.path.join(dest_root, "archive")
    os.makedirs(a, exist_ok=True); os.makedirs(b, exist_ok=True)
    src = os.path.join(a, ".probe"); dst = os.path.join(b, ".probe")
    with open(src, "wb") as f: f.write(b"x")
    try:
        os.replace(src, dst)           # cross-dir rename; raises OSError(EXDEV) if not same FS
        os.unlink(dst); return True
    except OSError as e:
        if e.errno == errno.EXDEV: return False   # FATAL: staging/archive not same FS (FR-I8)
        raise
```

### FR-S8 cheap zip member listing (OR-3)
```python
# Source: OR-3 — central-directory only, ZIP64-safe, works on encrypted archives
import zipfile
def zip_members(path):
    try:
        with zipfile.ZipFile(path) as z:      # reads central directory, not member bytes
            return [i.filename for i in z.infolist()]
    except zipfile.BadZipFile:
        return None                            # record container=true anyway; listing best-effort
```

### Shannon entropy for the sensitive `.env` / encrypted-container heuristic (OR-7)
```python
import math
from collections import Counter
def shannon_bits_per_char(s: str) -> float:
    if not s: return 0.0
    n = len(s); c = Counter(s)
    return -sum((v/n) * math.log2(v/n) for v in c.values())
# loose thresholds (recall-first): base64 token ≥ ~3.5, hex ≥ ~2.5 over strings ≥20 chars;
# whole-file entropy ≥ 7.9 bits/byte + size % 512 == 0 + no signature → "encrypted-container, review"
```

## State of the Art

| Old Approach | Current Approach | When Changed | Impact |
|--------------|------------------|--------------|--------|
| HFS+ `Backups.backupdb` directory hardlinks | APFS snapshot-based Time Machine (TMA) | macOS 11 Big Sur (2020) | Era-split: pre-11 = inode-reuse walk; 11+ = `diskutil apfs listSnapshots` + `mount_apfs -s` (root+FDA). Detect variant before choosing read strategy (OR-8) |
| Bitcoin Core `wallet.dat` = Berkeley DB | Modern = SQLite descriptor wallet; all modern wallets BIP39-seed-only | ongoing | Renamed-wallet detection needs magic bytes (BDB `0x00053162`) AND the seed phrase is the whole secret → BIP39-in-prose is the top recall lever (OR-7) |
| iWork `.pages`/`.numbers`/`.key` = directory packages | iWork '13+ = flat zips | 2013 | The `is_dir` bundle rule is load-bearing precisely here (Q-12) |
| `cp` + separate WAL copy for backup | `Connection.backup()` / `VACUUM INTO` | SQLite 3.27+ (Python 3.7+) | Consistent, sidecar-free live snapshot; `cp` of a live WAL DB is unsafe (Q-31) |

**Deprecated/outdated:**
- `tmutil` for enumerating APFS TM snapshots: too limited; use `diskutil apfs listSnapshots` + `mount_apfs` (OR-8).
- `videohash` (unmaintained) — irrelevant to M1 but noted for later phases.
- Relying on `st_nlink`/inode caches across attaches: unstable (why fclones was rejected, G-14).

## Assumptions Log

| # | Claim | Section | Risk if Wrong |
|---|-------|---------|---------------|
| A1 | The M1 perf gates (`dupes` <30s, hash lookup <1ms, ≤1.3× 3-drive) PASS on stdlib sqlite3 with the declared indexes | Q-27/Q-28 | If a real corpus breaks a bar, may need `ANALYZE` tuning or (last resort) APSW; benchmark before the 10-drive run |
| A2 | The `backup()` API does not starve under the §11.1 hot writer at 10M rows | Q-31 | If it starves, fall back to `VACUUM INTO` (longer read-lock, smaller artifact) — both are pre-vetted |
| A3 | 100% recall on a labelled sensitive corpus is achievable with the layered `sensitive.yaml` | OR-7/Q-14 | The 100%-on-knowns bar is signed off at M2 with real data; M1 authors the file and Tier-1 patterns; residual recall risk is carried, not closed, in M1 |
| A4 | Embedding the BIP39 (2048) + Monero (1626) wordlists as data (no pip dep) is acceptable | Standard Stack | If a maintained wordlist package is preferred, it must pass the legitimacy gate; embedding public-domain lists avoids the dependency |
| A5 | Creating all remaining §10 tables (incl. M3's `plans`/`plan_items`) empty in the M1 migration is the right extend-never-migrate move | Pitfall 7 | If the team prefers to defer `v_unaccounted` to M3, the view+plan tables can be deferred — but then M5's retirement proof surface isn't testable in M1 |
| A6 | Exact macOS wallet-app data paths (Electrum/Exodus/Ledger/Trezor) need verification on real installs before hard-coding | OR-7 | Wrong paths reduce recall for app-data wallets; recall-first over-flagging + magic bytes mitigate |
| A7 | Browser-extension vault detection via extension-id path + `{"data":…,"iv":…,"salt":…}` JSON signature in LevelDB `.ldb`/`.log` catches MetaMask/Rabby/Trust | D2-09 | If the vault JSON schema differs by version, recall drops; over-flag on extension-id path alone as backstop |
| A8 | No new pip package is required for M1 (YAML parsing already handled in M0) | Standard Stack / OQ-1 | If `config.py` has no YAML parser, `PyYAML` must be added via the legitimacy gate |

**If this table looks long:** most entries are empirical thresholds the briefs explicitly leave "gated on real data" — they are validation targets, not blockers, and every one has a recall-safe or perf-safe fallback.

## Open Questions

1. **How does M0 parse the existing YAML configs? (OQ-1)**
   - What we know: `junk.yaml`/`bundles.yaml` exist; `pyproject.toml` lists no YAML library.
   - What's unclear: whether `config.py` already vendors/parses YAML or the seeds are unused so far.
   - Recommendation: `grep -n yaml src/diskarchiver/config.py` at plan time. If no parser, adding `PyYAML` is the *only* new-dependency candidate and must pass the legitimacy gate. If M0 uses TOML only, consider whether the configs should be TOML-native to avoid the dep entirely (NFR-8 "config in one TOML" suggests a TOML preference).

2. **`dir_decisions` representation for keep-dominance + cascade (D2-18)**
   - What we know: decisions are per-directory, cascade to subtree, child overrides parent; each is a classification-row status transition + event.
   - What's unclear: whether directory decisions live in a dedicated table or are derived on the fly from Tier-1 rule hits + Gate-1 `approve/reject` rows.
   - Recommendation: a `dir_decisions(drive_id, dir, verdict, source, cascades)` working table populated from rule hits and Gate-1 actions, resolved by most-specific-path-wins; planner designs the exact shape. This is the largest disposition-mechanics design task.

3. **`capture` fused-tee eligibility precision (§11.2.4 vs D2-12 broad tee)**
   - What we know: SPEC §11.2.4 tees only *rule-confident keeps*; D2-12 broadens to *anything not matching a skip rule*.
   - What's unclear: the exact eligibility predicate and the bounded write-pool sizing.
   - Recommendation: tee anything not matching a skip rule (D2-12 governs), discard-if-hash-known, auto-clean-if-later-skipped (D2-13); size the bounded dest-write pool to destination bandwidth, not drive count (Q-28).

4. **Sensitive bounded content-sniff ceiling (D2-07, Claude's discretion)**
   - What we know: type-gate (text/`.json`/`.txt`/`.env`/`.pem`/small binaries) + size ceiling, tunable.
   - Recommendation: a config parameter (e.g. `max_sniff_bytes: 65536`) per rule family; seeds/keys live in tiny files, so a 64 KiB ceiling covers them cheaply. Sniff reads the source only while attached (single-touch G2).

## Environment Availability

| Dependency | Required By | Available | Version | Fallback |
|------------|------------|-----------|---------|----------|
| Python 3.13 (uv) | Whole phase | ✓ (via uv; system is 3.11.6) | 3.13 | Run under `uv run`; do not use system 3.11 |
| SQLite (stdlib) | Catalog, `backup()`, `VACUUM INTO` | ✓ | needs ≥3.27 for `VACUUM INTO` | verify `sqlite3.sqlite_version` at plan time |
| `blake3` | Hashing, sentinel derive_key | ✓ | 1.0.9+ | none needed |
| `exiftool` binary | EXIF (M0, reused) | verify | — | signals degrade (M0 already handles) |
| macOS `diskutil` / `mount_apfs` | APFS TM snapshot enumerate/mount | ✓ (macOS) | OS | HFS+ path needs no external tool |
| Full Disk Access (TCC) | Reading APFS TM snapshots + protected user data | grant once | — | `mount_apfs -s` requires root; reading protected data requires FDA (G-3) |
| YAML parser | Reading the three config files | **verify (OQ-1)** | — | TOML-native configs, or gated `PyYAML` install |
| An external APFS volume | `preflight-dest`, CAS, the M1 gate | user-supplied at runtime | — | `preflight-dest` blocks fatal-capability failures |

**Missing dependencies with no fallback:**
- The real runtime APFS destination mount is required for the M1 gate ("preflight passes on the user's runtime mount") — this is user-supplied hardware, exercised at gate time.

**Missing dependencies with fallback:**
- YAML parser (OQ-1) — TOML-native or gated install.
- Full Disk Access — if not granted, APFS TM reads fail with opaque EPERM; `doctor`/`preflight` should detect and instruct (G-3).

## Validation Architecture

> nyquist_validation is enabled (config.json: `workflow.nyquist_validation: true`).

### Test Framework
| Property | Value |
|----------|-------|
| Framework | pytest 8+ (installed); ruff 0.6+ for lint |
| Config file | `pyproject.toml` `[tool.pytest.ini_options]` (testpaths=["tests"], markers: slow/hardware/benchmark) |
| Quick run command | `uv run pytest -m "not slow and not hardware and not benchmark" -x` |
| Full suite command | `uv run pytest` |
| Layout | `tests/unit/`, `tests/integration/`, `tests/chaos/` (established M0) |

### Phase Requirements → Test Map
| Req ID | Behavior | Test Type | Automated Command | File Exists? |
|--------|----------|-----------|-------------------|-------------|
| FR-C9/D2-02 | Keep-dominance: one keep sighting keeps the object; skip needs all sightings skipped | unit | `pytest tests/unit/test_disposition.py -x` | ❌ Wave 0 |
| FR-S6/D2-05 | Junk auto-`skip:junk`, invisible in manifest; AppleDouble sibling rule | unit | `pytest tests/unit/test_junk.py -x` | ❌ Wave 0 |
| G-11 | Backup-tree marker gating: user `Documents/` inside a backup NOT blanket-skipped | unit | `pytest tests/unit/test_junk.py::test_backup_tree_scope -x` | ❌ Wave 0 |
| FR-S7/Q-12 | `is_dir` bundle disambiguation (package vs flat `.pages`); name+marker; one tree_instances row | unit + integration | `pytest tests/unit/test_bundles.py tests/integration/test_bundle_fixture.py -x` | ❌ Wave 0 |
| FR-S8/OR-3 | zip central-dir listing; `container=true`; tar not enumerated | unit | `pytest tests/unit/test_containers.py -x` | ❌ Wave 0 |
| FR-S11/Q-14 | 100% recall on labelled sensitive corpus; sensitive overrides skip; routes to sensitive/; BIP39 checksum; magic-byte renamed wallet | unit + integration | `pytest tests/unit/test_sensitive.py tests/integration/test_sensitive_fixture.py -x` | ❌ Wave 0 |
| FR-S12/Q-30 | HFS+ dir-hardlink walk reads unique bytes ≈1× (not N×); tree_instances per snapshot; APFS variant routed to mount path | integration (hardware/fixture) | `pytest tests/integration/test_time_machine.py -m hardware -x` | ❌ Wave 0 |
| FR-S12/Q-29 | Errored member → sentinel + `incomplete=1`; identical-modulo-error copies don't silently diverge | unit | `pytest tests/unit/test_tree_hash.py -x` | ❌ Wave 0 |
| FR-I1/I4/D2-15 | temp+rename+fsync+re-hash; partial never `staged`; interrupted copy restarts | unit + chaos | `pytest tests/unit/test_cas.py tests/chaos/test_ingest_kill9.py -x` | ❌ Wave 0 |
| FR-I2/D2-13 | keep-only staged; teed-then-skipped auto-cleaned, never counted | integration | `pytest tests/integration/test_capture_fused.py -x` | ❌ Wave 0 |
| FR-I5 | dest absent → `ingest --pending` completes on re-attach | integration | `pytest tests/integration/test_deferred_ingest.py -x` | ❌ Wave 0 |
| FR-I6/NFR-5 | `backup()` → integrity_check → atomic-rename; kill-9 during snapshot never yields torn file; live DB undamaged | chaos | `pytest tests/chaos/test_snapshot_kill9.py -x` | ❌ Wave 0 |
| FR-I7/I8/NFR-10 | EXDEV probe fatal-blocks; degrade capabilities warn; ingest refuses on rename-probe fail | unit + integration | `pytest tests/unit/test_preflight.py -x` | ❌ Wave 0 |
| FR-Q1/Q2/Q3/NFR-4 | objects + location sets; `dupes` <30s @ 10M synthetic; same-content/same-name views; EXPLAIN QUERY PLAN uses indexes | integration (benchmark) | `pytest tests/integration/test_dedup.py tests/integration/test_scale_bench.py -m benchmark -x` | ❌ Wave 0 |
| NFR-13 | 3-drive elapsed ≤1.3× slowest; one slow drive doesn't stall others; single writer holds | integration (hardware/benchmark) | `pytest tests/integration/test_multivolume.py -m "hardware or benchmark" -x` | ❌ Wave 0 |
| FR-D4/R4 | lifecycle transitions timestamped in events; drive status advances registered→…→ingested | unit | `pytest tests/unit/test_lifecycle_events.py -x` | ❌ Wave 0 |
| FR-C9/§8.6.1 | skip-manifest tree render; approve/reject/defer cascade; child overrides parent | unit + integration | `pytest tests/unit/test_manifest.py tests/integration/test_gate1_approval.py -x` | ❌ Wave 0 |

### Sampling Rate
- **Per task commit:** `uv run pytest -m "not slow and not hardware and not benchmark" -x` + `uv run ruff check`
- **Per wave merge:** `uv run pytest -m "not hardware"` (includes chaos + benchmark on synthetic corpora)
- **Phase gate:** full suite green + the two perf benchmarks (synthetic 10M `dupes` <30s; 3-drive ≤1.3× on real drives) + `preflight-dest` PASS on the user's real APFS mount + `EXPLAIN QUERY PLAN` evidence that `v_unaccounted`/`dupes` use indexes.

### Wave 0 Gaps
- [ ] `tests/unit/test_disposition.py`, `test_junk.py`, `test_bundles.py`, `test_containers.py`, `test_sensitive.py`, `test_tree_hash.py`, `test_cas.py`, `test_preflight.py`, `test_manifest.py`, `test_lifecycle_events.py`
- [ ] `tests/integration/test_bundle_fixture.py`, `test_sensitive_fixture.py`, `test_time_machine.py`, `test_capture_fused.py`, `test_deferred_ingest.py`, `test_dedup.py`, `test_scale_bench.py`, `test_multivolume.py`, `test_gate1_approval.py`
- [ ] `tests/chaos/test_ingest_kill9.py`, `test_snapshot_kill9.py`
- [ ] **Fixtures:** a synthetic 10M-row/4M-object catalog generator (reused for NFR-4 + NFR-5); a labelled sensitive corpus (testnet wallets, throwaway keys, KeePass db, Ethereum keystore, BIP39 phrase in prose, decoys); a small HFS+ TM sparsebundle + an APFS TM volume (hardware-marked); both-forms bundle fixtures (package + flat `.pages`/`.pkg`).
- [ ] No new framework install — pytest/ruff already present.

## Security Domain

> security_enforcement is enabled (config.json: `security_enforcement: true`, ASVS level 1, block_on: high).

### Applicable ASVS Categories

| ASVS Category | Applies | Standard Control |
|---------------|---------|-----------------|
| V2 Authentication | no | Single-user local CLI; no auth surface |
| V3 Session Management | no | No sessions |
| V4 Access Control | partial | Source drives mounted read-only where OS allows (NFR-1/G5); macOS Full Disk Access requested, not bypassed (no `noowners` TCC-bypass, CVE-2020-9771) |
| V5 Input Validation | **yes** | Parameterized SQL everywhere (never interpolate paths/hashes/EXIF — M0 pattern); bounded reads for sniff/header (`max_sniff_bytes`); YAML/TOML config loaded with a safe loader (never `yaml.load` without `SafeLoader`); zip listing via `zipfile` (no extraction → no zip-slip in M1) |
| V6 Cryptography | **yes** | BLAKE3 only (DD-4, DD-20 lock); never hand-roll; sentinel via `blake3.derive_key` with a fixed context string; no encryption of archive (NG5) |
| V7 Error Handling & Logging | yes | Read errors recorded per-file, never abort (FR-S4); every mutation dual-written to `events` + JSONL inside the txn (FR-R2/R4); **sensitive content bytes must NEVER be logged** — log the hit path + rule id only, never the matched secret material |
| V12 File & Resources | **yes** | No source writes (audited, NFR-1); CAS temp+atomic-rename+fsync (FR-I4); no symlink following that escapes the source volume (`realpath` + containment check, Q-32); path-length/char handled by FR-I7 probes |

### Known Threat Patterns for this stack

| Pattern | STRIDE | Standard Mitigation |
|---------|--------|---------------------|
| SQL injection via file paths/hashes | Tampering | Parameterized SQL only (M0 `FILE_UPSERT_SQL` pattern); never f-string SQL |
| Accidental source-drive write | Tampering | Read-only mount where possible + code-level no-write audit (NFR-1/DD-5); `capture` writes only to dest CAS |
| Torn/corrupt catalog snapshot | Denial (data loss) | `Connection.backup()` + `integrity_check` + atomic-rename + never-drop-last-good rotation (Q-31/NFR-5) |
| Partial CAS object recorded as staged | Tampering (integrity) | temp+fsync+re-hash-from-dest before `staged`; `os.replace` atomicity (FR-I4) |
| Secret material leaked into logs/manifest | Information disclosure | Log rule id + path only; the skip manifest itemizes sensitive *hits* (paths), never contents (FR-S11) |
| YAML deserialization RCE | Elevation | Use `SafeLoader` (or TOML); config is user-authored but treat as untrusted input |
| Symlink/reparse-point escape at scan | Tampering | Never follow links blindly; `realpath` + source-volume containment (Q-32; placement is M3 but the scan-walk guard applies now) |
| Zip-slip on member extraction | Tampering | N/A in M1 — listing only, no extraction (OR-3); flag for M2+ if extraction is ever added |
| macOS TCC bypass via mount flags | Elevation | Request Full Disk Access properly; never use `mount_apfs -o noowners` to sidestep TCC (CVE-2020-9771) |

**Block-on-high note:** the highest-severity M1 security concerns are integrity (torn snapshot, partial-staged object) and information-disclosure (secret bytes in logs). All three have concrete, tested mitigations above; none is an unresolved high finding.

## Sources

### Primary (HIGH confidence)
- `SPEC.md` §8.2–8.6.1, §10 (+ views), §11/§11.1/§11.2, §12.1–12.4, §15, §16, §17 (G-8/G-11/G-12/G-15/G-16/G-17/G-18), §18 (OR-3/OR-7/OR-8) — the normative contract.
- `.planning/phases/02-.../02-CONTEXT.md` — locked decisions D2-01..D2-21.
- `.planning/REQUIREMENTS.md`, `.planning/ROADMAP.md §Phase 2`, `.planning/STATE.md`.
- `src/diskarchiver/catalog/schema.sql`, `catalog/writer.py`, `catalog/migrations.py`, `scan/pipeline.py`, `platform/base.py` — the M0 extension points (read directly).
- `config/junk.yaml`, `config/bundles.yaml` — present seeds (read directly).
- `research/B5-performance.md` Q-27 (catalog scale), Q-28 (multi-volume) — with sqlite.org/limits, optoverview, phiresky, voidstar citations.
- `research/B6-data-model.md` Q-29 (Merkle w/ unreadable), Q-30 (inode-reuse), Q-31 (WAL snapshot) — with git-internals, sqlite.org/backup, sqlite.org/lang_vacuum, inode(7), apple-wiki citations.
- `research/A-tracked-or-items.md` OR-7 (sensitive recall), OR-8 (TM access) — with trufflehog/gitleaks/BIP39/eclecticlight/derflounder citations.
- `research/B2-config-seeds.md` Q-11 (junk), Q-12 (bundles), Q-14 (sensitive.yaml authoring) — with github/gitignore, Apple LSTypeIsPackage, keythereum, KeePass citations.

### Secondary (MEDIUM confidence)
- The M1-gated research briefs' "Research findings (2026-07-05)" sections — desk-complete, primary-source-cited, but their empirical thresholds (recall %, exact wallet paths, perf margins) remain "gated on real data."

### Tertiary (LOW confidence)
- None relied upon; all claims trace to SPEC or a cited brief.

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH — all deps pre-installed and version-pinned; zero new packages; verified against `pyproject.toml`.
- Architecture: HIGH — SPEC §10/§11/§12 are normative and the M0 code shape is read directly.
- Pitfalls: HIGH — each is a documented SPEC gotcha (G-8/G-11/G-12/G-15/G-16/G-18) or a cited brief finding with a concrete mitigation.
- Sensitive recall (A3) / perf margins (A1) / TM read-amplification (Q-30): MEDIUM — designs are settled; the numeric bars are validated with real/synthetic data during the phase, all flagged in the Assumptions Log.

**Research date:** 2026-07-07
**Valid until:** ~2026-08-07 (30 days — the SPEC and briefs are stable; SQLite/APFS/macOS behaviors are slow-moving). Re-check only if the destination FS choice changes (D2-19) or a YAML/dependency decision (OQ-1) is revisited.
