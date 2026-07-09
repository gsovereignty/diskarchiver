# diskarchiver — PRD & System Specification

## Part I — Product Requirements (PRD)

### 1. Background & problem statement

~50 USB sticks, external hard drives, and optical discs (DVD/CD) accumulated over a decade
hold the owner's personal data — family photos, documents, media, old project files —
duplicated many times over by ad-hoc backup habits. The same file may exist on 5+ drives
under different paths. Drives cannot all be attached at the same time; at any moment most
are offline.

The goal is to consolidate **all valuable unique data** into a single, organized,
human-browsable archive at a user-designated destination, with enough confidence to then retire the source
drives — and then to keep that archive current: new material dropped into a designated
`INGEST/` directory is continuously processed into the archive by a monitor service.
Research (`RESEARCH.md`) established that no existing tool covers the pipeline
end-to-end; the chosen approach is a thin custom tool (SQLite catalog + local-LLM-assisted
classification), optionally composed with Immich for photo browsing (§13), on top of a
destination the design treats as a plain directory —
no particular storage hardware or filesystem type is assumed (DD-9), with the single
structural requirement that staging, `INGEST/`, and the archive tree share one filesystem
so files move by rename, never by a second copy (DD-3).

### 2. Users

Users are technical, comfortable with CLIs. Secondary consumers: family members
browsing the finished archive (via any file browser and Immich), and future-decades-self, who must
be able to read the archive without any custom tooling surviving.

### 3. Goals

- **G1 — Completeness with proof.** Every file on every source drive is either (a) present
  and hash-verified in the archive, or (b) explicitly excluded by a reviewable rule. No drive
  is retired without a machine-checkable proof of this.
- **G2 — Single-touch drives.** Each source drive needs to be attached for as few sessions as
  possible (ideally one), since the drive carousel is the scarce, tedious resource. Multiple
  drives are processed **simultaneously** (G7) so carousel sessions overlap.
- **G3 — Human-sensible archive.** The output is plain folders in open formats that make
  sense to a person browsing in 2040 with no special software: photos by time/event, documents
  by topic, etc.
- **G4 — Radical deduplication.** One canonical copy per unique file in the archive;
  the catalog retains the full provenance (every drive+path each file was found at).
- **G5 — Safety.** The pipeline never deletes or modifies anything on a source drive. All
  destructive-adjacent decisions (exclusions, drive retirement) are explicit, reviewed, and
  reversible until the final physical decommissioning, which is a human act outside the tool.
- **G6 — Living archive.** Consolidation is not a one-shot project: after (and during) the
  drive campaign, files dropped into the destination's `INGEST/` directory are automatically
  catalogued, classified, placed, and verified by a monitor service (§8.10).
- **G7 — Throughput through parallelism.** The design processes multiple attached volumes
  concurrently end-to-end (scan, classify, ingest), and avoids every avoidable byte-copy
  (§11.2), to minimize total elapsed project time.

### 4. Non-goals

- **NG1.** Multi-user, server, or GUI product polish. CLI + generated HTML reports suffice.
- **NG2.** Byte-perfect forensic preservation of drive images.
- **NG3.** Perceptual/near-duplicate deduplication as a blocking feature — exact-content dedup
  is required; near-dup handling for photos is delegated to Immich's review tooling (OR-1).
- **NG4.** Automated deletion of anything, anywhere, ever. The tool proposes; the human
  disposes. (Moves *within the destination* — INGEST processing, archive materialization —
  are renames, not deletions.)
- **NG5.** Offsite backup, encryption, redundancy. The tool's job ends at a verified
  local archive on the destination; replicating or backing up the destination is the user's
  operational concern, entirely outside this tool.
- **NG6.** Failing-drive **rescue**. The tool detects and reports drive-health problems and
  halts reads on a suspect drive (FR-D5); imaging/recovery (ddrescue etc.) is a human
  operation outside this tool's scope.
- **NG7.** Filesystem drivers/support. If the host OS cannot mount and read a filesystem,
  diskarchiver does not see it (G-10). The tool never ships or requires filesystem drivers.

### 5. Success metrics

- **M1.** 100% of catalogued files per retired drive verified-in-archive or rule-excluded
  (query returns zero unaccounted files) — this is the retirement gate (FR-V4).
- **M2.** Duplicate factor measured and reported.
- **M3.** ≥95% of unique files receive a classification without manual per-file intervention
  (rules + LLM combined); manual review queue ≤5%.
- **M4.** Zero incidents of data modified or lost on a source drive attributable to the tool.
- **M5.** End state: all ~50 drives retired; archive complete and verified at the destination.
- **M6.** Ongoing: every file dropped into `INGEST/` is archived+verified or sitting in the
  review queue within 24 h of arrival; zero files silently lost or stalled (FR-W*).

### 6. Assumptions & constraints

- **A1.** Primary workstation: macOS (Apple Silicon), attaching drives via USB and optical
  discs via a USB DVD reader. The tool is **optimized for macOS but designed to run on Linux
  and Windows** as well: all OS-specific behavior (volume identity, mounting, SMART, sleep
  inhibition, filesystem-event monitoring, timestamp setting) is isolated behind a platform
  adapter (DD-11, NFR-12). Sources are whatever filesystems the host OS can mount (NG7).
- **A2.** Destination: a user-designated mounted directory — nothing more — **supplied at
  runtime** (config or flag), never fixed at design time. **The design is
  destination-agnostic (NFR-10, DD-9): no storage hardware, topology (local disk, DAS, RAID,
  network share, …), or filesystem feature is assumed**, with one structural requirement:
  `staging/`, `INGEST/`, and `archive/` live on the **same filesystem** so content moves
  between them by atomic rename (DD-3, FR-I8). All integrity guarantees are provided by the
  tool, and the destination is interchangeable at any point (the archive+catalog survive
  wholesale relocation).
- **A3.** LLM access is **local-only**: at least one local inference endpoint (Ollama,
  LM Studio, llama.cpp server, vLLM — anything OpenAI-compatible on localhost) configured;
  the provider abstraction (NFR-11) admits **no cloud adapters**. Classification quality and
  throughput are therefore bounded by workstation hardware (OR-6).
- **A4.** Scale envelope: ≤50 drives/discs, ≤100 TB total raw, ≤50 M raw files, ≤20 M unique
  files. Design margins sized to 2× these numbers.
- **A5.** Wall-clock: scanning is I/O-bound on old USB hardware (USB2 ≈ 30 MB/s → ~9 h/TB).
  Total read time across all drives is expected to be *weeks of elapsed time*; the design
  must tolerate interruption everywhere (NFR-2) and recovers elapsed time by running several
  volumes in parallel (G7, NFR-13) and by eliminating redundant copies (§11.2).

---

## Part II — System Specification

### 7. Architecture overview

```
   source drives         ┌──────────────────────────────────────────────────┐
  (several attached      │ workstation — macOS primary; Linux/Windows       │
   at once, read-only;   │ capable via platform adapter (DD-11)             │
   USB disks + DVDs)     │  diskarchiver CLI                                │
      │  │  │            │   ├─ scan: walk + hash + extract  ── per drive,  │
      ├──┼──┼────────────┼──►│         pipelines run concurrently (§11.1)   │
      │  │  │            │   ├─ classify: selection keep/skip (FR-C9),    │
      │  │  │            │   │   then placement — rules tier + local LLM    │
      │  │  │            │   ├─ ingest: stage keep-objects ─────────────────┼──► destination (mounted dir,
      │  │  │            │   ├─ plan/review/apply: materialize archive      │     chosen at runtime; one filesystem)
      │  │  │            │   │   by same-device RENAME from the CAS         │     ├─ staging CAS   (§10.3)
      │  │  │            │   ├─ watch: INGEST/ monitor service (§8.10) ◄────┼───── ├─ INGEST/     (drop zone)
      │  │  │            │   └─ verify/retire: proofs per drive             │     ├─ archive tree  (§12)
      │  │  │            │  catalog.sqlite  (source of truth, §10)          │     └─ immich (optional, §13)
                         └──────────────────────────────────────────────────┘
```

Components:

| ID | Component | Responsibility |
|---|---|---|
| C1 | **Catalog** (SQLite) | Source of truth: drives, scans, files, objects, classifications, plans, copies, exclusions, events |
| C2 | **Scanner** | Drive identity, drive-health monitoring (FR-D5), filesystem walk, hashing, metadata/EXIF extraction, sensitive-material detection (FR-S11), error capture |
| C3 | **Ingester** | Selection-gated copy of keep-classified content into the staging CAS — separate pass after scan+classify, same attach session (DD-2), fused with the scan read where safe (§11.2) |
| C4 | **Classifier** | Two stages — selection keep/skip (FR-C9), then placement; Tier-1 deterministic rules; Tier-2 local-LLM batches; taxonomy management |
| C5 | **Planner/Applier** | Move-plan generation, human review artifacts, archive materialization by rename (FR-P3), metadata restoration (FR-P7), hash verification |
| C6 | **Verifier** | Archive re-verification; per-drive retirement proofs; reports |
| C7 | **Photo endpoint** | *Optional:* Immich (external system) over `archive/memories`; near-dup review, faces, places |
| C8 | **Watcher** | Long-running INGEST/ monitor service: quiesce → hash → dedup → classify → place → verify for dropped files (§8.10) |

#### 7.1 Key design decisions

- **DD-1 — SQLite catalog as single source of truth.** One file, transactional, trivially
  backed up, ideal query surface for both SQL and LLM tooling. WAL mode; the catalog lives on
  the workstation SSD during the project and is snapshot-copied nightly to the destination
  (FR-I6).
- **DD-2 — Single-session, selection-gated ingest.** `scan` hashes and
  indexes every file but stages nothing by default. While the drive is still attached, the
  selection stage (FR-C9) — Tier-1 rules plus a Tier-2 LLM pass over metadata signals only
  (paths, sizes, MIME, EXIF; no content reads needed) — decides keep vs skip, and `ingest`
  then copies only keep objects into the staging CAS. One attach session still suffices (G2):
  scan → classify → approve skips (§8.6.1) → ingest run back-to-back while attached.
  Trade-off (accepted): kept bytes may be read twice (hash pass + copy pass), in
  exchange for never copying OS/application noise, which dominates raw file counts — and
  the fused-pass optimization (§11.2) removes the second read entirely for
  rule-confident keeps. After ingest, placement classification and archiving run entirely
  from the CAS; the drive never needs remounting.
- **DD-3 — Content-addressed staging (CAS) on the destination, same filesystem as the
  archive; materialization is a rename.** Staging stores each unique object once at
  `<destination>/staging/<hash[0:2]>/<hash>`. Because `staging/` and `archive/` are on the
  same filesystem (FR-I8, verified by FR-I7), `apply` materializes the archive tree by
  **atomic same-device rename** — content is written to the destination exactly once, at
  ingest. Additional placements of the same object (companion contexts §12.3, tree versions
  §12.4, backup trees FR-C10) are plain same-device copies of the first archived instance.
  **No hardlinks or reflinks anywhere in staging or the archive** — a 2045 reader on any OS
  must see only ordinary files (G-17).
- **DD-4 — Hash = BLAKE3-256** (fast, cryptographic, parallel; per RESEARCH.md). Stored as
  32-byte BLOB.
- **DD-5 — Copy, never move; source drives mounted read-only where possible** (macOS:
  `diskutil mount readOnly`; Linux: `mount -o ro`; Windows: volume write-protect where
  available — see G-2). The tool contains no code path that writes to a source drive.
  Optical media are inherently read-only.
- **DD-6 — Two-tier, two-stage classification.** Tier-1 deterministic rules (extension,
  MIME, EXIF presence, path patterns, junk lists, sensitive-material patterns FR-S11)
  classify the bulk for free; Tier-2 sends only ambiguous *unique* objects to the local LLM,
  batched, using signals already captured in the catalog + bounded content excerpts from
  staging. Classification runs in two **stages**: *selection* (keep/skip — is this worth
  copying at all, FR-C9) and *placement* (taxonomy category + destination path for kept
  objects); both stages use the same two-tier machinery. Content excerpts are available to
  the placement stage only — selection runs pre-ingest from metadata (DD-2).
  The product requires **no human labelling** anywhere; the only human step is reviewing the
  flagged `needs_review` queue (G5). The M2 classification gate is judged **label-free** — the
  deterministic Tier-1 rule is the pseudo-ground-truth for selection rule-agreement, and
  placement quality is judged by taxonomy-fit — never against a hand-labelled gold set.
- **DD-7 — Plans are data.** Classification and file-placement decisions are rows with
  status (`proposed → approved/modified/rejected`), never direct side effects. `apply` only
  executes approved rows and is idempotent/resumable. The INGEST watcher (C8) uses the same
  machinery with a reviewed **auto-apply policy** (§8.10) instead of per-item approval.
- **DD-8 — Photos optionally delegate to Immich** (if/when the user opts in, FR-F3) as an
  external library over the materialized `archive/memories` tree (files remain primary;
  Immich DB is an index, dumped into `_meta/`).
- **DD-9 — Destination filesystem agnosticism.** The destination is treated as a plain
  mounted directory. The tool requires only the minimal capability set in NFR-10 and assumes
  **no** filesystem features: no checksumming, no snapshots, no dedup, no CoW/reflinks, no
  extended attributes, no case sensitivity. Consequences: (a) integrity is carried entirely
  by tool-level hashing — write-path verification (FR-I1) plus *mandatory* scheduled
  re-verification sweeps (FR-V6), because bitrot detection cannot be delegated to the FS;
  (b) archive paths use a portable naming profile (§12.2) safe on the
  lowest-common-denominator target; (c) a destination conformance preflight (FR-I7)
  validates the mount — including same-filesystem atomic rename between `staging/`,
  `INGEST/`, and `archive/` — before any ingest; (d) file metadata (creation time, mtime)
  is set on the destination where the filesystem supports it and is *always* preserved
  authoritatively in the catalog (FR-P7). Provenance/metadata lives in the catalog and
  exported manifests, never in FS-specific mechanisms like xattrs.
- **DD-10 — Multi-volume parallelism.** Every per-drive stage (scan, selection, ingest,
  verify-drive) is an independent pipeline; N attached volumes run N concurrent pipelines
  sharing a global hash pool, a bounded destination-write pool, and a single batched catalog
  writer (§11.1). Global stages (placement classification, plan, apply, watch, verify-archive)
  run concurrently with drive pipelines. Nothing serializes on "the current drive."
- **DD-11 — Platform abstraction.** All OS-specific operations live behind one internal
  `Platform` interface: volume enumeration & identity (diskutil / lsblk+udev / WMI),
  read-only mounting, SMART & drive-health queries (smartctl), sleep inhibition
  (caffeinate / systemd-inhibit / SetThreadExecutionState), filesystem-event monitoring
  (FSEvents / inotify / ReadDirectoryChangesW via `watchdog`), and timestamp setting
  including birthtime where the OS allows. Core logic is pure-portable Python; the macOS
  adapter is complete in v1, Linux/Windows adapters are structurally present and CI-tested
  where the CI platform allows (NFR-12).
- **DD-12 — Local LLM only.** Tier-2 classification runs exclusively against local
  inference endpoints (A3, NFR-11). No file content, metadata, or telemetry ever leaves the
  workstation. Budgeting is in wall-clock/compute, not dollars (FR-C8, NFR-7).

#### 7.2 Implementation stack (decided)

| Slot | Decision | Rationale (verified) |
|---|---|---|
| Language/runtime | **Python 3.13** (standard build, not free-threaded) | IO-bound workload; ecosystem (osxphotos, PyExifTool); 3.13t penalty not worth it |
| Hashing | **`blake3`** (≥1.0.9) | Wheels for macOS arm64 / Linux / Windows; releases the GIL; `max_threads=AUTO` for big files; USB is the bottleneck, not hashing |
| EXIF/media metadata | **exiftool via PyExifTool** (sylikc fork ≥0.5.6, `-stay_open` batch) | Only option covering images + video + Apple `ContentIdentifier` (Live Photo pairing, §12.3); batch dozens–hundreds of paths per call; exiftool is cross-platform |
| MIME sniffing | **`puremagic`** (≥2.0) | Pure Python, zero dylib friction on any OS; only a first-pass gate — exiftool re-identifies media anyway |
| CLI framework | **`click`** 8.x | Dominant, stable, `CliRunner` test ergonomics |
| SQLite access | **stdlib `sqlite3`**, raw SQL + thin helpers, no ORM | Single-writer WAL + `executemany` in explicit transactions is ample; set `autocommit=False` explicitly (3.12+ semantics change); APSW only if profiling demands |
| Migrations | **Hand-rolled `PRAGMA user_version`** (§10.4) | The pattern mature single-file-DB CLIs actually use; ~30 LOC |
| FS event monitoring | **`watchdog`** (≥4.0) | One API over FSEvents / inotify / ReadDirectoryChangesW (DD-11); polling observer as universal fallback for network mounts |
| Drive health | **smartmontools (`smartctl --json`)** via platform adapter | Cross-platform SMART; `-d sat` for USB bridges (G-13); read-error monitor is the always-available fallback |
| Packaging | **uv** project, PEP 621 `pyproject.toml`, `[project.scripts]`, installed via `uv tool install .` | Default for personal CLIs; identical install story on all three OSes |
| Test/lint | **pytest + ruff** | Standard |
| Parallelism | **`ThreadPoolExecutor`** per §11.1 pipeline | blake3 releases GIL; no pickling/IPC cost; multiprocessing adds nothing |
| LLM | **Pluggable local-provider abstraction (NFR-11)**; adapters: OpenAI-compatible endpoint (covers LM Studio, vLLM, llama.cpp server, Ollama's compat mode) + native Ollama API | Local-only by design (DD-12); bounded-concurrency request loop; schema-validated structured output with retry-on-invalid |

External binaries (installed via Homebrew / apt / winget, checked by a `doctor` preflight):
`exiftool`, `smartctl`.

### 8. Functional requirements

Priorities: **[M]**ust, **[S]**hould, **[C]**ould. IDs are stable and referenced by the
traceability matrix (§16), gotchas (§17), and open questions (§18).

#### 8.1 Drive registration & identity (FR-D)

- **FR-D1 [M]** Register an attached volume: capture volume UUID (platform adapter; e.g.
  `diskutil info` on macOS), label, filesystem type, capacity, free space, hardware serial
  where available, media class (rotational / flash / optical), and a mandatory free-text
  physical description (e.g. "black WD 1TB, sticker 'photos 2013'"; "gold DVD-R, marker
  'wedding raw 2009'") — the sticker is the only durable identity for FAT32 media and
  optical discs without UUIDs (G-1).
- **FR-D2 [M]** Assign each drive a permanent catalog ID + human slug (`d07-wd-black-1tb`);
  print a suggested physical label for the drive.
- **FR-D3 [M]** **Manual identification on every attach.** Mounted volumes are never trusted
  automatically. Each time a source drive is plugged in, the user explicitly identifies it
  (`attach` command): the tool proposes the best match from the catalog (volume UUID, else
  fs-signature heuristic) alongside the stored physical description, and the user confirms or
  corrects the identification. Auto-detection only *suggests*; the human decision is
  authoritative and recorded (event log). An attachment never silently creates a new drive
  record or resolves ambiguously. Multiple confirmed attachments may be active
  simultaneously (DD-10); each binds one mount-point to one drive record.
- **FR-D3a [M]** All source-drive operations (`scan`, `ingest`)
  require a current user-confirmed attachment binding mount-point → drive record; they refuse
  to run otherwise. If recorded identity signals contradict the user's confirmation (UUID,
  capacity, fs type mismatch), the tool blocks with a warning until the conflict is
  explicitly resolved — either identification is wrong or the drive was reformatted.
- **FR-D4 [M]** Track lifecycle status: volumes `registered → scanned → classified →
  ingested → verified`; devices `active → retire-approved → retired` (§10.2.1), with
  timestamped transitions (event log, FR-R4).
- **FR-D5 [M]** **Drive-health monitoring — warn and stop, don't rescue.** At every attach,
  query SMART health (platform adapter → `smartctl`; best-effort — many USB bridges block
  SMART and optical media have none, G-13). During scan/ingest, monitor the read-error rate
  and I/O latency pattern per drive. If SMART reports a failing/pre-fail state, or read
  errors accumulate in a pattern indicating a failing drive (configurable thresholds:
  error count, error rate, consecutive-error runs, I/O timeouts), the tool **warns the user
  prominently and halts all reads on that drive** — the drive's pipelines stop, the device
  is flagged `suspect` in the catalog, and an event is logged. Reads resume only after an
  explicit user acknowledgement (`attach --accept-risk`, recorded as a waiver event).
  Rescue/imaging of failing media is out of scope (NG6); isolated read errors that do not
  trip the thresholds surface via FR-S4 and are resolved by explicit waiver.
- **FR-D6 [M]** **Drive request / locate flow.** Given any object, catalog path, or archive
  file, `locate` reports every drive holding a sighting (slug, physical description,
  lifecycle status) and, when a physical read is wanted (e.g. the user wants to view a file
  whose content is not yet staged, or re-verify a source), issues an explicit request:
  *"attach drive d07 — black WD 1TB, sticker 'photos 2013'"*. The subsequent attach flow
  (FR-D3/D3a) confirms the correct drive is connected before any read proceeds. Requests and
  their fulfilment are recorded in the event log.
- **FR-D7 [M]** **Staged-content access.** `extract` (copy out with original filename) and
  `cat` (stream) resolve content by hash or `<drive-slug>:<path>` from the CAS or the
  archive (§10.3) without touching any source drive. `locate` consults these first; a
  physical drive request (FR-D6) is issued only for content that is not staged.

#### 8.2 Scanning & indexing (FR-S)

- **FR-S1 [M]** Recursively walk the mounted volume, recording for every file: path relative
  to volume root (raw bytes preserved + NFC-normalized form, G-4), size, mtime, **creation
  time (birthtime) where the source filesystem provides it**, and flags (symlink,
  hardlink/inode, hidden, in-bundle). Creation times feed FR-P7 (earliest-wins restoration).
- **FR-S2 [M]** Compute BLAKE3-256 of full content for every regular file. No
  metadata-only shortcuts before a drive can be retired (integrity gate).
- **FR-S3 [M]** Resumable: scans checkpoint continuously; a re-run after interruption (drive
  unplug, crash, sleep) continues without rework and without duplicate rows (NFR-2).
- **FR-S4 [M]** Read errors are recorded per file (path, errno, offset if partial) and never
  abort the scan; the scan completes with an error manifest — unless the error pattern trips
  the FR-D5 failing-drive thresholds, in which case all reads on that drive halt. Files with
  errors block drive retirement until explicitly waived (error-waiver exclusion, FR-V3).
- **FR-S5 [M]** Extract lightweight content signals inline while the bytes are in hand:
  MIME/type sniff (magic bytes, not extension), EXIF/QuickTime metadata for images/video
  (DateTimeOriginal, GPS, camera make/model), basic text-encoding sniff for documents.
  Stored in the catalog so classification never needs the source drive (DD-2).
- **FR-S6 [M]** Junk/system noise filter (`.DS_Store`, `.Spotlight-V100/`, `.Trashes`,
  `Thumbs.db`, `desktop.ini`, `$RECYCLE.BIN/`, `System Volume Information/`, AppleDouble
  `._*` where the pair-file exists, empty files): still *catalogued* (completeness, G1) but
  auto-classified selection `skip:junk` by Tier-1 (FR-C9), hence never ingested. Filter list is
  user-editable config, versioned in the catalog (v0 seed: `config/junk.yaml`, including the
  AppleDouble sibling rule and backup-tree-scoped patterns per G-11).
- **FR-S7 [M]** macOS bundle detection (`.photoslibrary`, `.aplibrary`, `.app`, `.sparsebundle`,
  `.abbu`, …): record the bundle as a unit *and* its member files; classification treats
  bundles atomically (G-8). Configurable bundle-suffix list (v0 seed: `config/bundles.yaml`;
  a suffix counts only when the path is a directory — .pages/.pkg/.band exist in both
  package and flat forms — plus name+marker detection for pre-bundle iPhoto/iTunes folders).
- **FR-S8 [S]** Detect container files (zip/7z/rar/tar, dmg, iso; email stores mbox/PST) and
  record `container=true` + member listing where cheap (zip central directory). Recursive
  *hashing inside* containers is out of scope v1 (OR-3) — containers are ingested whole.
- **FR-S9 [S]** Per-scan summary on completion: files, bytes, error count, new-unique vs
  already-known bytes (novelty %), throughput; appended to the drive record.
- **FR-S10 [C]** Optional thumbnail extraction (images/video keyframes ≤256px) into the CAS
  sidecar during ingest (kept objects only), keyed by hash — enables visual review and LLM
  vision classification without remounting (supports FR-C6; cost/benefit per OR-5).
- **FR-S11 [M]** **Sensitive-material detection.** Detect files that look like cryptocurrency
  wallets, private keys, or other secret material, and flag the object `sensitive`.
  Detection is Tier-1 pattern-based (filename, path, magic bytes, bounded content sniff)
  with a Tier-2 local-LLM confirmation pass for ambiguous hits. Seed pattern set
  (user-editable, `config/sensitive.yaml`): wallet files (`wallet.dat`, Electrum/Exodus/
  Ledger/Trezor app data, Ethereum keystore JSON `{"crypto":{"cipher":...}`), BIP39
  seed-phrase candidates in small text files, private-key blocks
  (`-----BEGIN (RSA|EC|OPENSSH|PGP) PRIVATE KEY-----`), GPG keyrings (`secring.gpg`,
  `private-keys-v1.d/`), SSH keys (`id_rsa`, `id_ed25519`), browser/password-manager vaults
  (KeePass `.kdbx`, 1Password exports), macOS keychains (`.keychain-db`), certificates with
  keys (`.p12`, `.pfx`, `.pem` containing keys), `.env`/credential files with high-entropy
  secrets. **Sensitive always wins:** a sensitive flag forces selection `keep` (overriding
  any junk/os/application skip) and forces placement into the dedicated `sensitive/`
  taxonomy root (§12.1) — the files need no special software treatment beyond that; the
  user decides later what to do with them. Detection hits are itemized in review reports.
- **FR-S12 [M]** **Time Machine backup detection.** Detect macOS Time Machine backup trees —
  HFS+ era `Backups.backupdb/<machine>/<snapshot>/` structures and APFS Time Machine backup
  volumes/snapshot layouts — and record them as protected tree instances
  (`tree_instances.kind = 'backup:time-machine'`, one instance per machine+snapshot).
  These trees are exempt from selection skipping in their entirety (FR-C10).

#### 8.3 Ingest / staging CAS (FR-I)

- **FR-I1 [M]** `ingest <slug>` runs as a separate pass after scan + selection
  classification, normally in the same attach session (DD-2). Every selection-`keep`
  object sighted on the drive whose catalog state is `pending` (not yet staged **and not
  already archived** — §11.2) is copied to `staging/objects/<b3:0-2>/<b3-hex>` at the
  destination; the write is fsynced, then re-hashed from the destination before the catalog
  marks the object `staged` (write-path verification, distinct from FR-V2's later
  re-verification). Ingest requires every unique object on the drive to have a resolved
  selection (FR-C9) and presents the drive's skip manifest for approval before copying
  begins (§8.6.1).
- **FR-I2 [M]** Ingest covers exactly the keep set: every selection-`keep` unique object
  sighted on a drive must be `staged` or `archived` before the drive can advance to
  `ingested`; `skip` objects are catalogued, never staged.
- **FR-I3 [M]** Content leaves the CAS only by `apply`'s verified rename into the archive
  (FR-P3) — the tool contains no other code path that removes a CAS object. An explicit
  `cleanup` of residual CAS objects (e.g. objects whose plans were rejected) requires the
  object to be verified present in the archive or covered by an approved decision.
- **FR-I4 [M]** Interrupted copies are detected (temp-name + atomic rename) and restarted;
  a partially written object is never recorded as staged.
- **FR-I5 [S]** Ingest degrades gracefully when the destination is unavailable: scan and
  classification proceed regardless, and a later `ingest --pending` session copies from the
  re-attached drive (FR-D3 flow); the drive's status does not advance past `classified`
  until ingest completes.
- **FR-I6 [M]** Nightly `catalog.sqlite` snapshot copied to the destination alongside the
  CAS. With no offsite layer (NG5), this snapshot is the sole backup of the catalog — the
  only unrecoverable artifact mid-project (NFR-5).
- **FR-I7 [M]** **Destination conformance preflight** (`preflight-dest`): before first use
  (and re-runnable any time) verify the destination mount against the NFR-10 capability set —
  create/rename/delete probe files, atomic same-directory rename, **cross-directory rename
  between `staging/`, `INGEST/`, and `archive/` proving they share one filesystem (no
  EXDEV)**, mtime set-and-read-back fidelity, birthtime set-and-read-back where the platform
  offers it (record achievable granularity and capability), path-depth/length and
  filename-character limits, case-sensitivity behavior, free-space reporting, and sustained
  write throughput sample (including a many-small-files sample, G-16). Results are stored in
  the catalog (`events`) and gate ingest.
- **FR-I8 [M]** **CAS co-location.** The staging CAS, `INGEST/`, and the archive tree MUST
  reside on the same filesystem of the same target device, so that archive materialization
  (FR-P3) and INGEST processing (§8.10) are metadata-only renames — content is never copied
  a second time from CAS to archive. `preflight-dest` (FR-I7) enforces this; `apply` and
  `watch` refuse to run against a destination where the rename probe failed.

#### 8.4 Deduplication & catalog queries (FR-Q)

- **FR-Q1 [M]** Unique objects and their full location sets (drive, path, mtime per sighting)
  are first-class queryable entities (`objects` view/table over `files` grouped by hash).
- **FR-Q2 [M]** `dupes` reporting: duplicate factor overall and per drive; largest duplicate
  groups; per-drive novelty (bytes unique to that drive) — this tells the user which
  remaining drives are worth scanning next and which are pure copies.
- **FR-Q3 [M]** Same-content-different-name and same-name-different-content reports
  (classic backup-drift analysis) available as SQL views.
- **FR-Q4 [S]** Path-provenance aggregation per object: the set of all directory names it
  ever lived under, ranked — primary input signal to classification (FR-C4).
- **FR-Q5 [C]** `export` of catalog subsets to JSON/CSV/parquet for external analysis.

#### 8.5 Classification (FR-C)

- **FR-C1 [M]** A user-editable **taxonomy** file (versioned in the catalog) defines the
  archive's top-level structure and rules of placement. Seed taxonomy in §12.1; finalizing it
  against real catalog data is an M2 gate.
- **FR-C2 [M]** **Tier-1 rules engine**: deterministic classification by MIME/extension,
  EXIF presence, path patterns, size bands, junk lists, sensitive patterns (FR-S11),
  Time Machine detection (FR-S12). Rules are declarative (config file),
  auditable, and re-runnable; every rule hit records which rule fired. Target: ≥80% of unique
  objects classified by Tier-1 (photos with EXIF alone should dominate). V0 seeds:
  `config/categories.yaml` (extension→kind map, tree-root markers, date-plausibility bounds,
  kind→taxonomy map) + `config/junk.yaml` + `config/sensitive.yaml`.
- **FR-C3 [M]** **Tier-2 local-LLM classification** for the remainder: batched calls through
  the provider abstraction (NFR-11 — bounded-concurrency requests against the configured
  local endpoint) over *unique objects only*, using catalog signals — all provenance paths
  (FR-Q4), size, MIME, EXIF summary, container membership — plus, at placement stage,
  bounded content excerpts read from the CAS (first N KB of text; thumbnails if FR-S10).
  Selection-stage Tier-2 uses metadata signals only — content is not yet staged (DD-2).
  Validated on a live localhost run against the deterministic Tier-1 rule as
  pseudo-ground-truth (label-free, selection-only rule-agreement on the decidable subset);
  placement quality is judged by taxonomy-fit, not rule-agreement — no hand-labelled slice.
- **FR-C4 [M]** LLM outputs are structured, per stage — selection:
  `{selection: keep|skip, skip_reason, confidence, rationale, needs_review}`; placement:
  `{category, dest_path_suggestion, confidence, rationale, needs_review}`. Below a
  confidence threshold ⇒ review queue, never silent placement — and never a silent skip:
  low-confidence selections default to `keep` pending review (§8.6.1).
  NOTE: the on-wire JSON key remains `disposition` to keep prompt_version/input_digest
  stable (FR-C5); renamed to `selection` in docs only pending a future migration.
- **FR-C5 [M]** Every classification row records `tier`, `rule_id|model+prompt_version`,
  `input_digest` (what the model saw), timestamp — full auditability and re-run idempotency.
- **FR-C6 [S]** Vision-assisted classification for unlabelled images (no EXIF, scanner
  output, memes vs family photos) via thumbnail batches against a local vision-capable
  model (depends FR-S10, OR-5).
- **FR-C7 [S]** Feedback loop: manual corrections during review are stored and compiled into
  few-shot examples / new Tier-1 rules so later batches improve (mirrors AI File Sorter's
  learn-from-approval pattern, per RESEARCH.md).
- **FR-C8 [C]** Run estimator: before a Tier-2 run, print object count, token estimate, and
  projected wall-clock on the configured local model (measured tokens/s); hard cap per run
  by max objects and max hours (G-21, OR-6).
- **FR-C9 [M]** **Selection stage — what to copy, decided after indexing.** Every
  unique object (or tree instance, §12.4) receives a selection before ingest: `keep` or
  `skip:<reason>`, reasons v1: `os` (OS/system trees), `application` (installed programs and
  their executable payloads), `cache`, `installer` (downloadable installers, disk images of
  software), `junk` (FR-S6 noise), `empty`. **Application *data* is `keep`** — user
  profiles, save files, mail stores, documents nested inside machine-backup trees; the
  LLM's central selection task is separating OS/app scaffolding from user data buried
  inside *ad-hoc* machine backups (G-11). Tier-1 path/system-tree rules decide the bulk;
  Tier-2 judges ambiguous directories and trees from metadata only. Selection is
  per-object across all sightings and **keep dominates**: one keep-worthy sighting keeps the
  object; a skip verdict must hold for every sighting. Two absolute overrides: sensitive
  objects are always `keep` (FR-S11), and members of Time Machine trees are always `keep`
  (FR-C10). Skips become retirement-relevant only once approved (§8.6.1); unresolved or
  low-confidence selections default to `keep`.
- **FR-C10 [M]** **Time Machine backups are retained losslessly — every file version kept,
  every snapshot reconstructible.** Selection rules (including `skip:os` /
  `skip:application`) never apply inside a detected Time Machine tree (FR-S12); every
  member of every snapshot is selection `keep`. Materialization **folds** the snapshot
  set instead of expanding it, under `archive/backups/time-machine/<machine>/` (§12.1):
  - `latest/…` — the newest snapshot reproduced in full as a plain, browsable tree of
    ordinary files;
  - `versions/<path>/<name>@<snapshot-stamp>.<ext>` — every **superseded** file version
    (a (path, content) pair not present in the latest snapshot), materialized exactly
    once, stamped with the first snapshot it appeared in. Each version file carries the
    mtime/birthtime recorded in *that* snapshot — a deliberate per-sighting exception to
    FR-P7's earliest-wins rule, which continues to govern the object's placements
    elsewhere in the archive;
  - `snapshots/<snapshot-stamp>.tsv` — one plain-text manifest per snapshot (member
    relpath, BLAKE3, size, mtime, birthtime), so any snapshot's complete composition is
    exactly reconstructible with standard tools, no diskarchiver required (NFR-6).
  Nothing Time Machine recorded is lost: every distinct file version exists physically
  exactly once (~1× unique bytes instead of N× expanded trees, G-18), and the
  snapshot → (path → content) mapping survives in open plain text. `verify-archive`
  (FR-V2) sweeps `latest/` and `versions/` normally and re-derives each manifest from the
  catalog as a cross-check. Ad-hoc, non-Time-Machine backup folders ("Backup of old PC/")
  are *not* covered by this rule — they go through normal selection (FR-C9).

#### 8.6 Planning, review & apply (FR-P)

- **FR-P1 [M]** `plan` compiles approved classifications into a concrete move-plan:
  one row per object → final `archive/…` path, with collision resolution (§12.2) applied
  deterministically.
- **FR-P2 [M]** Human review artifacts: HTML/markdown summary per category (counts, size,
  sample listings, low-confidence items with thumbnails/excerpts, itemized sensitive hits),
  plus a diffable plan file. Approval granularity: whole-category, subtree, or per-item.
- **FR-P3 [M]** `apply` materializes approved plan rows by **atomic same-device rename**
  CAS → archive tree (FR-I8/DD-3): the first placement of an object renames the CAS file to
  its archive path; additional placements of the same object (companions §12.3, tree
  versions §12.4, backup trees FR-C10) are same-device copies of the first archived
  instance, re-hashed after copy. `apply` then restores file metadata per FR-P7 and marks
  the row `applied+verified`. Rename does not rewrite content, so the ingest-time
  write-path verification (FR-I1) carries; renamed placements are additionally covered by
  FR-V2 sweeps.
- **FR-P4 [M]** `apply` is idempotent and resumable; partial failure leaves the catalog
  accurately reflecting what was applied.
- **FR-P5 [M]** Nothing in `plan`/`apply` reads source drives; CAS + catalog are sufficient
  (consequence of DD-2; makes the carousel truly single-touch).
- **FR-P6 [S]** Plan re-generation after taxonomy changes produces a *migration* plan
  (renames within the archive) rather than re-staging content.
- **FR-P7 [M]** **File-metadata preservation.** For every archive file, `apply` (and the
  watcher, §8.10) sets: mtime = best-known original mtime, and **creation time (birthtime)
  = the earliest creation time observed across all sightings of that object** (falling back
  to earliest mtime when no sighting carried a birthtime). Where the destination filesystem
  or host OS cannot set a given field (probed by FR-I7 — e.g. birthtime is not settable on
  most Linux filesystems), the authoritative value is preserved in the catalog and in the
  `_meta/` manifest exports; the archive never *depends* on filesystem metadata fidelity
  (DD-9), but MUST carry it wherever the filesystem is capable. Timestamp semantics per G-5:
  when multiple sightings disagree, earliest wins for both creation time and mtime.

#### 8.6.1 Review & approval semantics (normative)

Everything the tool does mechanically is safe — copying *more* is never harmful. Human
approval is therefore reserved for exactly two decision types, the ones that lose data or
shape the final archive:

**Gate 1 — Selection approval (per drive: what may be left behind).**
*What is approved:* the drive's **skip manifest** — the set of unique objects that will
never be copied and will therefore cease to exist when the drive is retired. Approving a
skip means "I agree this content need not survive retirement."
*Unit of approval:* never individual files, but the **decision groups** that produced them:
one Tier-1 rule hit-set (e.g. `rule:os-windows-tree` — 812k files, 41 GB, under
`d07:/Backup of old PC/Windows/`) or one Tier-2 tree/directory verdict (e.g.
`llm:skip:application — "Adobe CS2 install media", 9 files, 4.1 GB`), each presented with
counts, bytes, and sample paths.
*When:* interactively at `ingest` time, while the drive is attached — overturning a skip
later would require re-attaching the drive (G2), so review happens while reversal is cheap.
Choices per group: **approve** / **reject** (→ keep) / **defer** (→ keep for now, flagged).
Approved skips are recorded as `approved` selection rows — exactly what `v_unaccounted`
cites at retirement (FR-V3).
*Keeps are never gated:* copying is the safe direction; no keep requires a human decision.
Sensitive objects (FR-S11) and Time Machine trees (FR-C10) can never appear in a skip
manifest.

**Gate 2 — Placement approval (global: where kept content goes).**
*What is approved:* plan rows — object/tree → final `archive/…` path — compiled from
placement classifications (FR-P1).
*Unit of approval:* whole category (`memories/photos — 214k objects, all high-confidence`),
decision group / subtree, or per-item for the review queue (low confidence, companion
conflicts §12.3, diverged trees §12.4).
*When:* any time before `apply`; no drive attached. Wrong placements are cheap to fix later
(FR-P6 migrations), so this gate optimizes for throughput, not paranoia.
*Watcher exception:* the INGEST watcher (§8.10) auto-approves placements at or above a
configured confidence threshold under a reviewed **auto-apply policy** — the policy itself
(threshold, eligible categories) is the approved artifact; every auto-applied row is
evented and reported in the daily digest, and remains reversible via FR-P6 migration.

**Mechanics.** `review` emits the HTML pack + a diffable plan file (FR-P2);
`approve` / `reject` / `retag <selector>` record decisions, where selectors address
`rule:<id>`, `group:<llm-batch-group>`, `category:<node>`, `tree:<id>`, `item:<id>`, or
`confidence:<x`. Every decision is a status transition on classification/plan rows (DD-7)
plus an event (FR-R4); nothing is approved by editing files in place.
**Cross-tier resolution rule:** for one (object, stage), `manual` outranks `llm` outranks
`rule`; within a tier the newest `approved`/`modified` row wins and older rows become
`superseded`. A rules re-run never overrides an existing manual or approved-LLM row.

#### 8.7 Verification & retirement (FR-V)

- **FR-V1 [M]** Every archived file is hash-verified: staged content is re-hashed from the
  destination at ingest (FR-I1); rename placements inherit that verification (rename does
  not rewrite content); copy placements (second and subsequent placements of an object,
  FR-P3) are re-hashed after copy.
- **FR-V2 [M]** `verify-archive`: full re-hash sweep of the archive tree vs catalog
  (scheduled/on-demand); success is the precondition for drive retirement (FR-V4) and for
  any residual-CAS cleanup (FR-I3). This is the *sole* integrity mechanism the design relies
  on — filesystem-level checksumming/scrubbing, where the destination happens to offer it,
  is a bonus, never a substitute (DD-9).
- **FR-V3 [M]** `verify-drive <id>`: machine-checkable proof that every catalogued file on
  the drive is (a) verified in the archive, (b) covered by an approved skip selection
  (decision group cited, §8.6.1), or (c) manually excluded / error-waived (waiver cited).
  Output: signed-off report stored in the catalog + printable summary.
- **FR-V4 [M]** `retire <device-slug>` operates on **devices** (§10.2.1): it requires
  FR-V3 to pass with zero unaccounted files for *every volume on the device*, flips device
  status, and prints the physical-action checklist (wipe/destroy/shelve — human decision, G5).
- **FR-V5 [S]** Random-sample byte-compare (not just hash) of k files per drive at retirement
  as a paranoia check against hasher bugs.
- **FR-V6 [M]** Continuous integrity, tool-level (Must under DD-9, since bitrot
  detection cannot be delegated to an unknown filesystem): scheduled `verify-archive` sweeps
  (quarterly full re-hash, or rolling partial sweeps covering 100%/quarter). Detected damage
  is logged; because content moves (not copies) from CAS to archive (DD-3), the archive is
  the sole copy once a source drive is retired (NG5) and damage is reported as permanent
  loss unless the source drive still exists (locate flow, FR-D6). If the destination offers
  scrubbing/snapshots/redundancy, layer them on — as extras, outside the tool.

#### 8.8 Photo pipeline (FR-F)

- **FR-F1 [M]** Photos/videos materialize under `archive/memories/{photos,videos}/YYYY/
  YYYY-MM-DD[_event]/…` (§12.1) from EXIF DateTimeOriginal, falling back to the earliest
  mtime across all sightings, with an explicit `date-uncertain/` branch when no trustworthy
  date exists (G-5, G-6). Event slugs are curation-time renames applied via FR-P6 migration.
- **FR-F2 [M]** Companion-file pairing preserved through the pipeline: RAW+JPEG, video+THM,
  Live Photo HEIC+MOV, XMP/AAE sidecars move together and never dedup apart (G-7).
- **FR-F3 [C]** *Optional — deployed if and when the user opts in, any time after M3; the
  host is chosen at that point.* Immich on any Docker-capable host that can reach
  `archive/memories`, mounted as an **external library** (read-only over the primary tree);
  Immich Postgres dumps land in `_meta/` (DB on storage local to the Immich host, per G-19;
  media read from the tree). Nothing else in the pipeline depends on whether or where
  Immich runs.
- **FR-F4 [S]** Near-duplicate review (bursts, edits, re-encodes) via Immich's duplicate
  utility operating on the final tree; decisions there are curation, not archive mutation by
  this tool (NG3, OR-1).
- **FR-F5 [C]** iPhoto/Aperture/Photos library bundles: extract originals (Masters/originals
  folders) with library-aware handling rather than raw bundle recursion (OR-4).

#### 8.9 Reporting & UX (FR-R)

- **FR-R1 [M]** `status`: global dashboard — drives by lifecycle stage (all concurrently
  active pipelines visible), bytes scanned/staged/applied/verified, review-queue depth,
  INGEST backlog and processing lag (M6), error counts, drive-health flags.
- **FR-R2 [M]** Structured logging of every mutating operation (JSONL) + catalog `events`
  table; every object's history reconstructible.
- **FR-R3 [S]** Static HTML report generation (browsable without the tool) for review
  artifacts and per-drive retirement certificates.
- **FR-R4 [M]** Event log with timestamps for all lifecycle transitions (drives, scans,
  plans, retirement, watcher actions, health warnings) — supports M4/M6 audits.

#### 8.10 Ongoing ingest — the INGEST watcher (FR-W)

The destination contains a well-known drop directory, `<destination>/INGEST/`. A
long-running service (C8, `diskarchiver watch`) monitors it and processes every file into
the archive, so the archive stays current after (and during) the drive campaign (G6).
INGEST is on the same filesystem as staging and the archive (FR-I8), so every step below
that moves a file is an atomic rename.

- **FR-W1 [M]** `watch` monitors `INGEST/` recursively via the platform adapter's
  filesystem-event API (FSEvents / inotify / ReadDirectoryChangesW; polling fallback for
  event-less mounts) and additionally performs a full rescan of `INGEST/` at startup and
  on a slow timer, so no file is missed across service restarts (crash-safe, NFR-2).
- **FR-W2 [M]** Per-file flow, each step evented (FR-R4):
  1. **Quiescence:** wait until size+mtime are stable for a configurable window (and the
     file is not open for writing where the platform can tell) — never process a file still
     being written (G-23).
  2. **Hash** (BLAKE3-256) and record a sighting under the reserved `ingest` source
     (§10.5), preserving the INGEST-relative path as provenance and capturing mtime/
     birthtime for FR-P7.
  3. **Dedup:** if the object is already `archived` (verified), the file is a duplicate —
     rename it to `INGEST/_duplicates/<original-relpath>` for user disposal (the tool never
     deletes, NG4). If already `staged`, rename to `_duplicates/` likewise.
  4. **Stage:** otherwise rename the file into the CAS (`staging/objects/…`) — same-device,
     atomic, no copy — and mark the object `staged` (hash already computed from the same
     bytes; a post-rename re-hash verifies, cheap on destination-local storage).
  5. **Classify:** run selection + placement (Tier-1, then Tier-2 local LLM). Files
     deliberately dropped by the user default to `keep`; Tier-1 junk (e.g. `.DS_Store`)
     is renamed to `INGEST/_rejected/` rather than archived. Sensitive detection (FR-S11)
     applies and routes to `sensitive/`.
  6. **Place:** at or above the auto-apply confidence threshold (§8.6.1), compile and apply
     the plan row immediately — rename CAS → archive path, restore metadata (FR-P7), update
     the catalog and the `_meta/` manifest. Below threshold: the object stays staged and
     enters the normal review queue (Gate 2); nothing remains in `INGEST/` itself.
- **FR-W3 [M]** Auto-apply policy is explicit, reviewed config: confidence threshold,
  eligible categories, and whether sensitive hits auto-place into `sensitive/` (default
  yes). Every watcher action appears in a daily digest report (FR-R3) and in `status`
  (INGEST backlog, lag, counts by outcome).
- **FR-W4 [M]** Crash-safety: every step is idempotent and resumable; a file mid-flow at
  crash is re-discovered by the startup rescan and re-processed without duplicate catalog
  rows (hash-keyed) or lost files (a file is always in exactly one of: `INGEST/`,
  `_duplicates/`, `_rejected/`, CAS, or the archive).
- **FR-W5 [S]** Placement hints: files dropped under `INGEST/<taxonomy-node>/…` treat the
  subdirectory as a placement hint that boosts Tier-1 confidence (e.g.
  `INGEST/documents/finance/2026-tax.pdf` places directly).
- **FR-W6 [S]** Service lifecycle: `watch` runs in the foreground (for launchd/systemd/
  Windows-service supervision by the user) or `--once` for a single drain pass; it
  coexists with concurrent drive pipelines (DD-10) and takes the same advisory locks as
  `apply` for archive-mutating steps (§11.1).

### 9. Non-functional requirements (NFR)

- **NFR-1 [M] Source immutability.** No code path writes to source drives; mount read-only
  where the OS allows (G-2). *Verify: code audit + mount-flag check in scan preflight.*
- **NFR-2 [M] Resumability everywhere.** Any command killed at any point resumes without
  data loss or duplicate work: WAL transactions, checkpointed walks, atomic CAS writes,
  idempotent watcher steps. *Verify: kill -9 chaos tests in CI.*
- **NFR-3 [M] Throughput.** Hash+ingest sustains each source drive's sequential read speed
  (the drive, not the tool, is the bottleneck): ≥250 MB/s on USB3 SSD sources, multi-threaded
  BLAKE3, overlapped read/hash/write. Catalog inserts batched (≥5k rows/s aggregate across
  all concurrent pipelines).
- **NFR-4 [M] Scale.** Catalog performant at 10 M file rows / 4 M objects (A4 ×2): indexed
  hash lookups <1 ms, `dupes` reports <30 s. *Verify: synthetic-catalog benchmark.*
- **NFR-5 [M] Crash-safe catalog.** SQLite WAL + nightly snapshot copies to the destination (FR-I6); catalog
  loss must cost at most one day of re-scan, never staged content.
- **NFR-6 [M] Portability of output.** Archive tree + catalog export readable with zero
  custom code (plain files, SQLite, JSON) on any operating system — no links, no
  FS-specific features (DD-3). The tool can die; the archive must not care (G3).
- **NFR-7 [S] Tier-2 compute ceiling.** Full-corpus Tier-2 classification (A4 scale, after
  dedup and Tier-1) completes within ~2 weeks of wall-clock on the primary workstation with
  the configured local model (validated by the label-free M2 gate — the NFR-7 projection from
  measured tokens/s, see OR-6; enforced by FR-C8 caps). No cloud spend exists (DD-12).
- **NFR-8 [S] Single-binary ergonomics.** One installable CLI (`uv tool install`); config in
  one TOML file. The only long-running process is the optional INGEST watcher (`watch`,
  FR-W6), supervised by the platform's native service manager, not by the tool.
- **NFR-9 [C] Unattended sessions.** A drive scan+ingest (or set of concurrent sessions)
  runs to completion unattended — sleep inhibited via the platform adapter (caffeinate /
  systemd-inhibit / SetThreadExecutionState, G-3) — and notifies on completion/error.
- **NFR-10 [M] Destination filesystem agnosticism** (DD-9). The tool must operate correctly
  on any destination exposing: a mountable hierarchical directory tree, POSIX-ish open/read/
  write/rename/delete, atomic rename **including between the `staging/`, `INGEST/`, and
  `archive/` subtrees (one filesystem, FR-I8)**, ≥255-byte path components and ≥4096-byte
  paths (or gracefully detected lower limits, FR-I7), and best-effort mtime setting
  (birthtime setting where the platform offers it, FR-P7). Everything beyond this set
  (checksums, snapshots, xattrs, case sensitivity, sparse files) is optional and must be
  feature-probed at runtime, never assumed. The archive must survive being copied wholesale
  between destinations (e.g. rsync to entirely different storage) with zero loss of required
  information. *Verify: full-pipeline IT matrix on ≥3 dissimilar destination types + NFR-6
  review.*
- **NFR-11 [M] Pluggable local LLM provider.** All Tier-2 access goes through one internal
  interface — `classify_batch(items, prompt_version) → [structured results]` plus
  `estimate_run(items)` (tokens, projected wall-clock) and a capabilities probe (vision?
  max context? tokens/s?) — with providers selected in config, never in code paths.
  **Adapters are local-only (DD-12):** an OpenAI-compatible-endpoint adapter (LM Studio,
  vLLM, llama.cpp server, Ollama compat) and a native Ollama adapter; the abstraction
  admits no remote/cloud endpoints. Contract guarantees regardless of provider:
  schema-validated structured output (retry-on-invalid), request/result keyed by catalog
  object id, `input_digest` capture (FR-C5), run-cap enforcement (FR-C8), and resumable
  submission (a killed run resumes from the last completed batch). Model quality/throughput
  benchmarking (OR-6) is per-model, not baked into the design. *Verify: UT contract tests
  against a mock provider; IT with ≥2 real local adapters producing identical catalog
  effects.*
- **NFR-12 [M] OS portability.** The tool runs on macOS (primary, fully supported in v1),
  Linux, and Windows. All OS-specific behavior is confined to the platform adapter (DD-11);
  core pipeline, catalog, classification, planner, and watcher logic are pure-portable.
  Paths handled per §12.2's portable profile; no POSIX-only assumptions in core (e.g. no
  reliance on inode semantics beyond what the adapter abstracts). *Verify: unit suite green
  on all three OSes in CI; platform-adapter contract tests; macOS full IT, Linux/Windows
  smoke IT.*
- **NFR-13 [M] Multi-volume parallelism.** N attached volumes are scanned/ingested by N
  concurrent pipelines (DD-10) with near-linear elapsed-time scaling until destination write
  bandwidth, CPU, or the catalog writer saturates; one slow drive never stalls another
  drive's pipeline. *Verify: IT with ≥3 simultaneous source volumes; BM: 3-drive elapsed
  time ≤ 1.3× slowest single drive.*

### 10. Data model (normative schema, v1)

```sql
PRAGMA journal_mode=WAL;
PRAGMA user_version=1;                   -- schema version; migration policy in §10.4

CREATE TABLE devices (                    -- the physical object you hold & retire (§10.2.1)
  id INTEGER PRIMARY KEY,
  slug TEXT UNIQUE NOT NULL,             -- 'd07-wd-black-1tb' (sticker label)
  physical_desc TEXT NOT NULL,           -- 'black WD 1TB, sticker: photos 2013'
  hw_serial TEXT,
  status TEXT NOT NULL DEFAULT 'active'
    CHECK (status IN ('active','retire-approved','retired')),
  health TEXT NOT NULL DEFAULT 'unknown' -- FR-D5: SMART + read-error monitor verdict
    CHECK (health IN ('unknown','ok','suspect','failing')),
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);

CREATE TABLE drives (                     -- one row per VOLUME (a device may hold several)
  id INTEGER PRIMARY KEY,
  device_id INTEGER NOT NULL REFERENCES devices(id),
  slug TEXT UNIQUE NOT NULL,             -- 'd07a-macbackup' (device slug + partition letter)
  volume_uuid TEXT,                      -- platform volume UUID; NULL on FAT32/optical (G-1)
  fs_signature TEXT,                     -- fstype|volname|serial|size fallback identity
  label TEXT, fs_type TEXT, capacity_bytes INTEGER,
  media_kind TEXT NOT NULL DEFAULT 'rotational'
    CHECK (media_kind IN ('rotational','flash','optical','virtual')),
                                         -- confirmed at attach; drives reader parallelism (§11.1)
                                         -- 'virtual' is reserved for the INGEST source (§10.5)
  status TEXT NOT NULL DEFAULT 'registered'
    CHECK (status IN ('registered','scanned','classified','ingested','verified')),
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);

CREATE TABLE scans (
  id INTEGER PRIMARY KEY,
  drive_id INTEGER NOT NULL REFERENCES drives(id),
  started_at TEXT NOT NULL, finished_at TEXT,
  status TEXT NOT NULL CHECK (status IN ('running','interrupted','halted-health','complete','failed')),
  files_seen INTEGER DEFAULT 0, bytes_hashed INTEGER DEFAULT 0,
  errors INTEGER DEFAULT 0, tool_version TEXT NOT NULL
);
CREATE INDEX idx_scans_drive_status ON scans(drive_id, status);
                                         -- v_unaccounted's latest-complete-scan subquery (NFR-4)

CREATE TABLE files (                      -- one row per (drive, path): the LATEST observation (§10.2)
  id INTEGER PRIMARY KEY,
  drive_id INTEGER NOT NULL REFERENCES drives(id),
  first_scan_id INTEGER NOT NULL REFERENCES scans(id),
  scan_id  INTEGER NOT NULL REFERENCES scans(id),  -- last scan that observed this path
  missing_since_scan_id INTEGER REFERENCES scans(id), -- path vanished from drive (§10.2 — warn: drive mutated)
  path TEXT NOT NULL,                    -- NFC-normalized, '/'-separated, volume-relative
  path_raw BLOB,                         -- original bytes iff != normalized (G-4)
  size INTEGER NOT NULL, mtime TEXT, birthtime TEXT,   -- birthtime feeds FR-P7 (earliest wins)
  hash BLOB,                             -- BLAKE3-256; NULL only while scan in flight or on error
  mime TEXT, kind TEXT,                  -- kind: image|video|audio|document|archive|code|bundle-member|junk|...
  exif JSON,                             -- selective: dto, gps, make, model, dims, content_identifier
  bundle_root TEXT,                      -- non-NULL if inside a detected bundle (FR-S7)
  tree_instance_id INTEGER REFERENCES tree_instances(id),  -- member of a detected tree (§12.4)
  companion_group TEXT,                  -- sighting-level pairing key (§12.3)
  flags INTEGER NOT NULL DEFAULT 0,      -- bitfield: symlink, hidden, hardlink-dup, container, sensitive-hit
  error TEXT,                            -- errno/message if unreadable (FR-S4)
  UNIQUE (drive_id, path)
);
CREATE INDEX idx_files_hash ON files(hash, drive_id, size);
                                         -- covering (hash, drive_id, size): dupes/novelty
                                         -- reports stream off the index in hash order with
                                         -- no per-row table probe (NFR-4; Q-27 brief)

CREATE TABLE files_history (              -- superseded observations (content changed at same path)
  id INTEGER PRIMARY KEY,                -- copy of the old files row + superseded_by_scan_id
  file_id INTEGER NOT NULL, drive_id INTEGER NOT NULL, path TEXT NOT NULL,
  size INTEGER, mtime TEXT, hash BLOB, scan_id INTEGER,
  superseded_by_scan_id INTEGER NOT NULL REFERENCES scans(id)
);

CREATE TABLE tree_instances (             -- detected bundles & coherent trees (FR-S7, G-9, §12.4)
  id INTEGER PRIMARY KEY,
  drive_id INTEGER NOT NULL REFERENCES drives(id),
  root_path TEXT NOT NULL,
  kind TEXT NOT NULL,                    -- 'bundle:<ext>' | 'project:<marker>' | 'album'
                                         --   | 'backup:time-machine' (FR-S12/FR-C10)
  tree_hash BLOB NOT NULL,               -- Merkle: BLAKE3 over sorted (member relpath, member hash) pairs
  member_count INTEGER NOT NULL, total_bytes INTEGER NOT NULL, max_mtime TEXT,
  UNIQUE (drive_id, root_path)
);
CREATE INDEX idx_trees_hash ON tree_instances(tree_hash);

CREATE TABLE objects (                    -- unique content
  hash BLOB PRIMARY KEY,
  size INTEGER NOT NULL,
  state TEXT NOT NULL DEFAULT 'pending'  -- pending → staged (in CAS, FR-I1)
    CHECK (state IN ('pending','staged','archived')),  --   → archived (renamed to archive, FR-P3)
  staged_at TEXT, archived_at TEXT,
  sensitive INTEGER NOT NULL DEFAULT 0,  -- FR-S11: forces keep + sensitive/ placement
  thumb INTEGER NOT NULL DEFAULT 0       -- thumbnail present in CAS sidecar (FR-S10)
);

CREATE TABLE classifications (
  hash BLOB NOT NULL REFERENCES objects(hash),
  stage TEXT NOT NULL CHECK (stage IN ('disposition','placement')),  -- FR-C9 / FR-C1
  -- NOTE: the stage-1 concept was renamed "selection", but the stored token stays
  -- 'disposition' (renamed concept 'selection'); token migration deferred (separate task).
  tier TEXT NOT NULL CHECK (tier IN ('rule','llm','manual')),
  source TEXT NOT NULL,                  -- rule_id | model+prompt_version | user
  category TEXT NOT NULL,                -- selection stage (stored token 'disposition'): 'keep' | 'skip:<reason>' (FR-C9);
                                         -- placement: taxonomy node
  dest_suggestion TEXT,                  -- placement stage only
  confidence REAL, rationale TEXT,
  input_digest TEXT,                     -- hash of exactly what the model saw (FR-C5)
  status TEXT NOT NULL DEFAULT 'proposed'
    CHECK (status IN ('proposed','approved','modified','rejected','superseded')),
  created_at TEXT NOT NULL,
  PRIMARY KEY (hash, stage, tier, source)  -- cross-tier resolution rule: §8.6.1
);
CREATE INDEX idx_classifications_lookup ON classifications(hash, stage, status);
                                         -- v_unaccounted approved-skip branch (NFR-4)

CREATE TABLE plans (
  id INTEGER PRIMARY KEY,
  created_at TEXT NOT NULL,
  taxonomy_version TEXT NOT NULL,        -- taxonomy the plan was compiled against (FR-P6)
  status TEXT NOT NULL DEFAULT 'draft'
    CHECK (status IN ('draft','in-review','approved','applying','applied','superseded')),
  notes TEXT
);

CREATE TABLE plan_items (                 -- exactly one of hash / tree_instance_id is set
  id INTEGER PRIMARY KEY,
  plan_id INTEGER NOT NULL REFERENCES plans(id),
  hash BLOB REFERENCES objects(hash),    -- single-object placement
  tree_instance_id INTEGER REFERENCES tree_instances(id),  -- whole-tree placement (§12.4)
  src_sighting_id INTEGER REFERENCES files(id),  -- the sighting whose name/dir context won (§12.2, §12.3)
  dest_path TEXT NOT NULL UNIQUE,        -- collision-resolved, archive-relative (§12.2)
  companion_group TEXT,                  -- pairing key for FR-F2 (§12.3)
  status TEXT NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending','applied','verified','failed','skipped')),
  CHECK ((hash IS NULL) != (tree_instance_id IS NULL))
);
CREATE INDEX idx_plan_items_hash ON plan_items(hash);
CREATE INDEX idx_plan_items_tree ON plan_items(tree_instance_id);
                                         -- v_unaccounted verified-in-archive branch (NFR-4)

CREATE TABLE exclusions (                 -- manual excludes + error waivers, cited by FR-V3
                                          -- (rule/LLM skips live in classifications, §8.6.1)
  id INTEGER PRIMARY KEY,
  rule_id TEXT NOT NULL,                 -- rules-config id | 'manual' | waiver reference
  scope TEXT NOT NULL CHECK (scope IN ('object','path-pattern','error-waiver')),
  hash BLOB, pattern TEXT,
  file_id INTEGER REFERENCES files(id),  -- error-waiver target (FR-S4/FR-V3)
  rationale TEXT NOT NULL, created_at TEXT NOT NULL
);

CREATE TABLE events (                     -- FR-R4 audit trail
  id INTEGER PRIMARY KEY, at TEXT NOT NULL, actor TEXT NOT NULL,
  kind TEXT NOT NULL, subject TEXT NOT NULL, detail JSON
);
```

Views: `v_object_locations` (object → all drive/path sightings), `v_dupes`,
`v_drive_novelty`, `v_object_earliest_times` (earliest birthtime/mtime per object across
sightings, feeding FR-P7), and the retirement gate (FR-V3 is literally "this view returns
zero rows for the drive"):

```sql
CREATE VIEW v_unaccounted AS              -- files on a drive not yet safe to lose (FR-V3)
SELECT f.drive_id, f.id AS file_id, f.path, f.hash, f.error
FROM files f
WHERE f.scan_id = (SELECT MAX(s.id) FROM scans s                 -- latest COMPLETE scan only
                   WHERE s.drive_id = f.drive_id AND s.status = 'complete')
  AND f.missing_since_scan_id IS NULL
  AND NOT EXISTS (SELECT 1 FROM plan_items pi                    -- (a) verified in archive
                  WHERE pi.status = 'verified'
                    AND (pi.hash = f.hash
                         OR pi.tree_instance_id = f.tree_instance_id))
  AND NOT EXISTS (SELECT 1 FROM classifications c                -- (b) approved skip (§8.6.1)
                  WHERE c.hash = f.hash AND c.stage = 'disposition'
                    AND c.category LIKE 'skip:%' AND c.status = 'approved')
  AND NOT EXISTS (SELECT 1 FROM exclusions e                     -- (c) manual exclusion /
                  WHERE (e.scope = 'object'       AND e.hash = f.hash)      --     error waiver
                     OR (e.scope = 'path-pattern' AND f.path GLOB e.pattern)
                     OR (e.scope = 'error-waiver' AND e.file_id = f.id));
```

A drive with **no** complete scan yields all-rows-unaccounted by construction (the
subquery returns NULL ⇒ no rows match ⇒ `verify-drive` separately asserts a complete scan
exists before consulting the view).

Query-plan notes (from the Q-27 scale analysis, NFR-4): the indexes declared above exist
specifically so every `NOT EXISTS` branch of `v_unaccounted` and the `dupes`/novelty
reports resolve by index, never by table scan, at the 10 M-row envelope — verified by
`EXPLAIN QUERY PLAN` in the NFR-4 benchmark. Two residual cautions: (a) the
`path GLOB e.pattern` exclusion branch is inherently index-hostile — path-pattern
exclusions should use anchored prefixes (rewritable as a range predicate) wherever
possible, and the NFR-4 benchmark measures the view with and without pattern rows;
(b) plans depend on planner statistics — run `ANALYZE` (or `PRAGMA optimize`) after each
bulk ingest so they stay index-driven as the catalog grows.

#### 10.1 Conventions

All timestamps are TEXT, ISO-8601 UTC (`YYYY-MM-DDTHH:MM:SSZ`); source-filesystem
timestamps are stored as read (FAT's 2-second granularity and missing timezone are
preserved facts, interpreted only at classification time, G-5). Hashes are 32-byte BLOBs.
Paths are volume-relative, `/`-separated, NFC-normalized (raw bytes in `path_raw` when
they differ, G-4).

#### 10.2 Rescan & sighting semantics (normative)

A `files` row is the **latest observation** of a (drive, path). Scans walk in
deterministic byte-lexicographic path order. For each path encountered:

- **New path** → insert row (`first_scan_id = scan_id = current`), hash computed.
- **Known path, same (size, mtime)** → **full re-hash regardless** (no
  hash-reuse shortcut — every scan reads every byte). The stored hash then serves as a
  cross-check: a fresh-hash mismatch with unchanged (size, mtime) indicates silent
  corruption on the source or a previously bad read — raise a corruption event, keep both
  hashes (old row → `files_history`), and block the drive's retirement until resolved.
  Re-scans are therefore also corruption detectors, at the cost of full read time per
  re-attach; FR-V5's byte-compare sampling remains the backstop for consistently-bad reads.
- **Known path, changed (size, mtime)** → copy old row to `files_history` with
  `superseded_by_scan_id`, overwrite the row, re-hash. Source drives are treated as
  read-only, so this fires a **warning event**: the drive was mutated by something.

On scan completion, known paths *not* encountered get `missing_since_scan_id = current`
(also a warning event) and drop out of the retirement gate — the gate reasons only about
what is on the drive *now*, while `files_history` + missing markers preserve the full audit
trail. Resumption (FR-S3): an interrupted scan re-walks in the same order and skips paths
already observed by the current scan (`scan_id = current AND hash IS NOT NULL`) — the
walk is cheap relative to hashing; the commit batch (§11.1) is the checkpoint unit; no
separate journal exists.

##### 10.2.1 Devices vs volumes

A **device** is the physical object (sticker, retirement); a **volume/drive**
is one mountable filesystem on it. `register` creates the device and one drive row per
volume (multi-partition devices get suffixed slugs `d07a`, `d07b`). `attach` (FR-D3)
identifies a *volume* and thereby its device. Lifecycle: scanning statuses live on drives;
`retire` operates on **devices** and requires FR-V3 to pass for *every* volume on the
device. Optical discs are devices with (almost always) one volume and no SMART (G-13).

#### 10.3 CAS layout & access

```
staging/
  objects/<b3-hex[0:2]>/<b3-hex>          # full content, atomic tmp+rename write (FR-I4)
  thumbs/<b3-hex[0:2]>/<b3-hex>.jpg       # optional thumbnail sidecar (FR-S10)
```

`staging/` shares a filesystem with `archive/` and `INGEST/` (FR-I8): objects *enter* the
CAS by copy (from source drives) or rename (from INGEST), and *leave* it only by `apply`'s
rename into the archive. `extract`/`cat` (FR-D7) resolve content by hash or by
`<drive-slug>:<path>` via the catalog, restoring the original filename on extract.
`locate` (FR-D6) always checks the CAS/archive first: a physical drive request is issued
**only** for content that is not staged (pre-ingest or excluded).

#### 10.4 Schema versioning & migrations

`PRAGMA user_version` holds the schema version; the tool embeds an ordered, forward-only
migration list and applies pending migrations on open **after** copying the catalog to
`catalog.sqlite.pre-v<N>.bak`. Opening a catalog *newer* than the tool understands is a
hard refusal (upgrade the tool, never downgrade the data). Migrations are pure SQL,
tested against fixture catalogs of each historical version.

#### 10.5 The reserved INGEST source

The watcher's provenance is modeled with the same machinery as physical drives: a
reserved device+drive pair (slug `ingest`, `media_kind='virtual'`, created by
`preflight-dest`). Each dropped file becomes a `files` row (path = INGEST-relative path at
arrival; mtime/birthtime as observed) so provenance, dedup, and classification are uniform
with drive-sourced content. Because processed files are renamed out of `INGEST/`, their
rows are immediately marked with `missing_since_scan_id` semantics (the sighting is
historical by design); the retirement gate never applies to the `ingest` drive. Re-drops
of the same path follow the normal §10.2 supersede flow.

### 11. CLI specification

```
diskarchiver register            # FR-D1..D2 — interactive; prints slug + label to stick on drive
diskarchiver attach [<slug>]     # FR-D3/D3a — mandatory manual identification; SMART check (FR-D5)
diskarchiver locate <hash|path>  # FR-D6 — which drives hold this file; request a specific drive
diskarchiver extract <hash|slug:path> [-o DIR]   # FR-D7 — copy content out of CAS/archive, original name
diskarchiver cat <hash|slug:path>                # FR-D7 — stream content to stdout
diskarchiver preflight-dest      # FR-I7/I8 — destination conformance incl. same-FS rename probe
diskarchiver scan <slug>         # FR-S* — hash+index only, stages nothing; requires confirmed attach;
                                 #   run one per attached drive, concurrently (DD-10)
diskarchiver classify --stage selection|placement [--tier1|--tier2] [--max-objects N] [--max-hours H]  # FR-C2/C3/C9
diskarchiver ingest <slug>       # FR-I1/I2 — stage keep-objects; interactive skip-manifest approval (§8.6.1)
diskarchiver ingest --pending    # FR-I5 — complete deferred CAS copies on a later re-attach
diskarchiver approve|reject|retag <selector>     # §8.6.1 — record review decisions (rule/group/category/item)
diskarchiver status [--drive s]  # FR-R1 — incl. per-pipeline progress, INGEST backlog, health flags
diskarchiver dupes / report      # FR-Q2, FR-Q3, FR-R3
diskarchiver review [--serve] [--queue]          # FR-P2/§8.6.1 — HTML review pack / low-confidence queue
diskarchiver plan / apply        # FR-P1, FR-P3..P7 — apply = rename materialization
diskarchiver watch [--once]      # FR-W* — INGEST monitor service (foreground; supervise externally)
diskarchiver verify-archive      # FR-V2
diskarchiver verify-drive <slug> # FR-V3 — per volume
diskarchiver retire <device-slug># FR-V4 — per DEVICE; requires FR-V3 pass on all its volumes
diskarchiver export [--format]   # FR-Q5
diskarchiver doctor              # §7.2 — external binaries, platform adapter, LLM endpoint reachability
```

Conventions: exit 0 success / 1 partial-with-errors / 2 preconditions-unmet; `--json` on all
read commands; every mutating command supports `--dry-run`; config in
`~/.config/diskarchiver/config.toml` (platform-equivalent path on Windows); catalog path
configurable.

#### 11.1 Execution model — concurrency, locking, pipeline (normative)

- **Multiple CLI invocations are permitted concurrently — this is the normal mode of
  operation** (DD-10): one `scan`/`ingest` per attached drive, several drives at once, plus
  `classify`, `watch`, and read-only commands. Correctness comes from SQLite WAL
  with `busy_timeout=30s`, explicit short transactions (never held open across file I/O),
  and batched commits. Read-only commands run unrestricted (WAL readers don't block the
  writer).
- **Advisory locks** (lock files beside the catalog) serialize what must not overlap: one
  `scan`/`ingest` per *drive* (different drives proceed in parallel); one archive-mutating
  `apply` at a time (the watcher's auto-apply steps take the same lock in short bursts);
  one migration globally. `classify` may run while scans run — it touches only
  classification tables in short transactions.
- **Per-drive scan pipeline:** one *reader* stage per drive — sequential single-reader for
  `media_kind` `'rotational'` and `'optical'`, up to 4 concurrent readers for `'flash'`
  (set at attach, §10) — feeding a bounded buffer (default 128 MiB per drive) → BLAKE3
  hashing (a **global** thread pool shared by all drive pipelines, sized to CPU cores;
  per-file multithreaded hashing for files >8 MiB; blake3 releases the GIL) → a single DB
  writer batching commits every 500 files or 5 s per drive, whichever first. The commit
  batch is the resumability checkpoint (§10.2): work since the last commit is redone on
  resume, bounded by the batch size. The **ingest pipeline** (separate pass, DD-2) reuses
  the same shape with the hash stage replaced by CAS write (§10.3 atomic protocol) +
  re-hash-from-destination (FR-I1); destination writes from all pipelines go through one
  bounded write pool so concurrent drives don't thrash the destination.
- **What runs in parallel with what:** all per-drive pipelines with each other; Tier-1/
  Tier-2 classification with any scan; the watcher with everything (its archive renames
  briefly take the apply lock); `verify-archive`/`verify-drive` (read-only on content) with
  scans of other drives. The only global serialization points are the catalog writer
  (batched, NFR-3) and the apply lock.
- **Deferred-ingest queue (FR-I5) is not a data structure** — it is the catalog query
  `selection keep ∧ objects.state = 'pending' ∧ sighting on an attached drive`; nothing
  extra to persist, bound, or recover.

#### 11.2 Copy-avoidance & throughput optimizations (normative)

Architectural rules that eliminate avoidable work (G7). Each is a hard behavior, not a
tuning knob:

1. **Never stage known content.** `ingest` copies an object only if `objects.state =
   'pending'` — content already staged *or already archived* (from any earlier drive or
   INGEST drop) is never read from the source or written again. On late-campaign drives,
   which are mostly duplicates, ingest approaches zero bytes written.
2. **Never stage skipped content.** Selection runs before ingest (DD-2): junk, OS trees,
   caches, installers — the majority of raw file *count* — are never copied at all.
3. **Materialize by rename, not copy.** CAS → archive is a metadata operation (FR-I8,
   FR-P3); content crosses the bus to the destination exactly once. Only multi-placement
   objects incur destination-local copies.
4. **Fused hash+stage pass.** During `scan`, objects that a Tier-1 rule already marks
   selection-`keep` with rule-level confidence (e.g. EXIF-bearing media not matching any
   skip pattern) and whose hash is unknown are teed into the CAS *during the hash read* —
   temp-name write, then rename-on-hash-complete (and skip if the finished hash turns out
   to be already known: the temp file is discarded). This removes the second source read
   (G-12) for the bulk of kept bytes; ambiguous objects still wait for selection.
5. **Multi-volume parallelism.** N drives run N pipelines (DD-10, NFR-13); slow media
   (USB2, optical) no longer serializes the campaign.
6. **INGEST drops are renamed, never copied** — same-device from drop to CAS to archive
   (§8.10).
7. **Optical media read strategy:** strictly sequential single reader, no seek-back
   verification passes (verification happens from the CAS side); a scratched disc's
   retry storms trip the FR-D5 monitor rather than stalling other pipelines (G-24).

### 12. Archive layout & placement

#### 12.1 Taxonomy v1 (decided; research basis: LoC personal-archiving guidance,
datacurator-filetree, Johnny.Decimal principles; see `config/taxonomy.md`)

The primary split is **made-by-us vs collected** (creator vs collector) — it tracks both
sentimental value and future curation effort better than file format does. Top level is
frozen at nine buckets; new needs become second-level folders, never new roots.

```
archive/
  memories/                    # made by / depicting the family; timeline-organized
    photos/YYYY/YYYY-MM-DD[_event-slug]/   # planner places by capture date; event slugs
    videos/YYYY/YYYY-MM-DD[_event-slug]/   #   added later via curation → FR-P6 migration
    audio/                     # voicemails, family recordings
    memorabilia/<person>/YYYY/ # scanned kids' art, schoolwork, cards, certificates
  documents/                   # records of life/affairs, any format incl. scans
    {finance,legal,medical,education,work,property,identity,personal}/
  correspondence/              # person-to-person comms: letters, email exports (OR-3)
  projects/<YYYY_name>/        # original creative/technical work, whole trees (G-9, §12.4)
  library/                     # collected third-party content
    {music,ebooks,movies-tv,software,games}/
  sensitive/                   # FR-S11: wallets, private keys, credentials — segregated,
    {wallets,keys,credentials,other}/      #   no special software treatment; user triages later
  backups/                     # FR-C10: versioned backup sets, losslessly folded
    time-machine/<machine>/
      latest/…                             #   newest snapshot as a full ordinary tree
      versions/<path>/<name>@<stamp>.<ext> #   every superseded file version, exactly once
      snapshots/<stamp>.tsv                #   per-snapshot manifest: path, hash, size, times
  date-uncertain/              # media with no trustworthy date (FR-F1), pending curation
  _meta/{README,manifests,catalog-exports,retirement-reports,taxonomy-history}/
```

One-line inclusion rules (these feed Tier-2 prompts verbatim, FR-C1): *memories* = created
by or depicting the family, valued for sentiment (birthday video → here; downloaded film →
library); *documents* = records of legal/financial/medical/practical affairs regardless of
format (scanned lease → here; scanned love letter → correspondence); *correspondence* =
person-to-person communication in any medium; *projects* = original work products, kept
whole per project — files inside a project stay with the project; *library* = third-party
published content merely collected; *sensitive* = anything that looks like a wallet, key,
or credential (FR-S11) — always kept, always here, regardless of what else it resembles;
*backups* = versioned backup sets whose history must survive intact (Time Machine, FR-C10);
*_meta* = data about the archive, never content.
`_meta/README.md` is a plain-English map of the structure, shipped with every backup copy
(LoC guidance); there is deliberately **no** "unsorted" destination bucket — the staging
CAS plays that role and shrinks to zero (files only ever leave it), preventing landfill.

#### 12.2 Placement rules

- Dest filename = original name (most-common name among sightings wins; others recorded).
- **Portable naming profile (NFR-10, NFR-12):** dest paths are sanitized to the lowest
  common denominator across mainstream filesystems — UTF-8 NFC, no characters from
  `< > : " / \ | ? *` or control chars, no trailing dot/space in components, no
  Windows-reserved names (`CON`, `NUL`, `COM1`…), components ≤255 bytes, total path length
  within the limit measured by FR-I7. Sanitization is deterministic and the original name is
  recorded in the catalog.
- Collisions at identical dest — compared **case-insensitively** (the archive must behave
  identically on case-sensitive and case-insensitive destinations): deterministic suffix
  `name (2).ext` ordered by mtime; never overwrite.
- **File metadata restored per FR-P7:** mtime = best-known original; creation time =
  earliest across all sightings; set on the destination wherever the filesystem/OS is
  capable (probed, FR-I7), and always preserved authoritatively in catalog + `_meta`
  export — the archive never *depends* on filesystem metadata fidelity (DD-9).
- **Tree coherence rule (G-9):** objects inside a recognized project/directory-tree context
  are placed by their *tree*, not individually — file-by-file classification must not shred
  a source tree (e.g., a code project or an album folder) into scattered categories.
  Tier-1 marks tree roots; the planner places whole trees (mechanism: §12.4).

#### 12.3 Companion grouping algorithm (FR-F2, normative)

Companion groups are computed **per sighting directory** — never across drives:

1. Within one (drive, parent-directory), group files sharing a case-insensitive stem where
   the set contains ≥1 *primary* (image/video by kind) and ≥1 *companion* (RAW beside JPEG;
   `.mov` beside `.heic`/`.jpg`; `.thm`, `.xmp`, `.aae`, `.gpx` sidecars). Store the key in
   `files.companion_group` as `<drive-slug>:<dir>:<stem>`.
2. Live Photos are additionally (and preferentially) paired by Apple
   `ContentIdentifier` (QuickTime/MakerNotes UUID, captured into `exif` at scan time) —
   this survives renames and cross-drive divergence; stem-matching is the fallback.
3. At plan time the group travels with the **chosen sighting** (`plan_items.src_sighting_id`):
   the planner selects the placement sighting for the primary, then places that sighting's
   companions adjacently with the same date/event path. If a companion object's only copy
   lives in a *different* sighting (diverged drives), pair via ContentIdentifier when
   available; otherwise place the primary, leave the orphan companion in normal per-object
   flow, and flag the pair for review — never silently drop either side.
4. Dedup safety: two identical JPEGs whose RAW siblings differ are one *object* with two
   sightings in **different** companion groups; groups are sighting-level precisely so the
   plan can materialize the JPEG once per distinct pairing context if both groups are kept
   (collision rules §12.2 apply; the second materialization is a destination-local copy,
   FR-P3).

#### 12.4 Bundle & tree placement mechanism (FR-S7/G-9, normative)

- At scan time, tree roots are detected (bundle-suffix list for directory packages; project
  marker files per `config/categories.yaml`; Time Machine structures per FR-S12; "album"
  heuristics: directory whose files are ≥90% media sharing a tight mtime window) and
  recorded as `tree_instances` rows; members point back via `files.tree_instance_id`. Each
  instance gets a **Merkle tree-hash**: BLAKE3 over the sorted (member relpath, member
  content-hash) pairs.
- **Identical `tree_hash` across drives ⇒ the same tree**: structure is identical by
  construction, so "which sighting's layout wins" cannot arise; the planner places one
  instance (any) as a single `plan_items` row (`tree_instance_id` set).
- **Diverged copies** (same root name, different tree_hash) are *different versions*, not
  duplicates: default plan keeps the instance with the greatest member_count, tie-broken by
  latest max_mtime, and lists the others as versions requiring review (keep-both lands them
  as `<dest>_v2-<drive-slug>/`). Member objects shared between versions still dedup at CAS
  level — only the placement is per-version. Time Machine trees bypass diverged-copy
  defaulting entirely: their snapshot set is folded per FR-C10 (latest tree + superseded
  versions + manifests), never placed as competing versions.
- `apply` materializes a tree item by placing every member object at
  `dest_path/<member-relpath>` — rename from CAS for the member's first placement, then
  destination-local copies (re-hashed) for the rest — and the tree row is
  `verified` only when all members are. `v_unaccounted` credits members through their
  tree's plan item (see §10 view definition).

### 13. Immich integration (C7)

**Optional — deployed if and when the user opts in (any time after M3); the host is chosen
then (FR-F3).** Deploy on any Docker-capable host with access to `archive/memories` (the
workstation itself works) via Docker Compose (server + ML + Postgres w/ pgvector).
`archive/memories` as external library, watch enabled; Postgres data on storage local to
that host (not a network mount — per research/Q&A); `pg_dumpall` nightly into `_meta/`
(FR-F3). Immich placement is an operational choice; nothing in the pipeline depends on
whether or where it runs.
Immich is a *view/curation layer*: it never mutates the tree (external libraries are
read-only-ish by design); face/people/album curation lives in its DB and is backed up.

### 14. Integrity manifests & destination storage

There is no backup layer (NG5): the tool's responsibility ends at a verified archive on the
destination. Stated plainly: once a source drive is retired, the archive at the destination
is the **sole copy** of that drive's data (content moves from CAS to archive by rename —
there is never a second destination copy, DD-3). Any replication of the destination (RAID,
rsync, cloud sync, …) is the user's operational choice, invisible to and independent of the
tool.

`verify-archive` maintains a **portable checksum manifest** in
`_meta/manifests/` (hashdeep-compatible format: path, size, hash): the archive's integrity
is checkable on any machine and any OS with standard tools, no diskarchiver and no
particular filesystem required (NFR-6, DD-9). The manifest also carries the authoritative
per-file timestamps (FR-P7) for filesystems that could not store them.

Destination storage is deliberately unconstrained (NFR-10): anything presenting a mounted
directory that passes `preflight-dest` (FR-I7/I8) is acceptable — local disk, DAS, RAID
array, network share; the choice is outside this specification's scope and changeable
mid-project (the archive+catalog relocate wholesale). *Non-normative deployment note:*
RESEARCH.md's redundancy/checksumming suggestions (e.g. ZFS) remain reasonable operational
choices where the user's storage happens to offer them, but nothing in this specification
depends on them.

### 15. Milestones

| Milestone | Scope | Gate |
|---|---|---|
| **M0 — Walking skeleton** | schema, platform adapter (macOS), `register`, `attach` w/ SMART check (FR-D5), `scan` (hash+catalog only), `status` | scan 2 real drives concurrently; kill -9 resume test passes |
| **M1 — Selection + ingest + dedup** | selection Tier-1 rules (FR-C9), sensitive detection (FR-S11), Time Machine detection (FR-S12), skip-manifest approval (§8.6.1), CAS, `ingest` incl. fused pass (§11.2), `preflight-dest` (FR-I7/I8), `dupes`, novelty reports | 10 drives scanned+classified+staged, ≥3 concurrently; dup-factor report; preflight passes on the user's runtime mount |
| **M2 — Classification** | placement Tier-1 rules, taxonomy sanity-check vs real data, Tier-2 selection + placement on the live local endpoint (OR-6 throughput/quality data) | label-free gate over the live catalog: ≥80% Tier-1 coverage (FR-C2); placements fit the real taxonomy (taxonomy-fit, D3-12 — the label-free placement-quality signal); ZERO LLM selection skips accepted below the strict confidence threshold (structural, G1); LLM verdicts agree with the deterministic Tier-1 rule on the decidable SELECTION subset (rule-agreement, label-free accuracy proxy — disposition stage only); NFR-7 projection validated. No hand-labelled gold set |
| **M3 — Archive** | `plan/review/apply` (rename materialization, FR-P3), metadata restoration (FR-P7), `verify-archive` | first category fully materialized + verified; timestamps verified on destination |
| **M4 — Photos** | companion pairing validated; *optional:* Immich deploy as external library (FR-F3) | photos organized+browsable in the tree; near-dup review tested if Immich opted in (OR-1) |
| **M5 — Retirement** | `verify-drive`, `retire`, runbooks | first drive retired with certificate; M1–M5 metrics reviewed |
| **M6 — Living archive** | `watch` service (FR-W*), auto-apply policy, INGEST digest reporting, Linux/Windows smoke ITs (NFR-12) | INGEST drop → archived+verified end-to-end unattended; M6 metric holds over a 1-week soak |

---

## Part III — Traceability, risks, open questions

### 16. Requirements traceability matrix

Columns: requirement → priority → spec section(s) → component(s) → verification method →
linked risks/questions. Verification legend: **UT** unit test, **IT** integration test
(real/synthetic drives), **CH** chaos test (kill/unplug), **MR** manual review artifact,
**QY** catalog query/report, **BM** benchmark, **AU** audit of logs/code.

| Req | Pri | Spec § | Comp | Verification | Risks/OR |
|---|---|---|---|---|---|
| FR-D1 | M | 8.1, 10 | C2 | IT: register real FAT32/exFAT/APFS drives + a DVD | G-1, G-24 |
| FR-D2 | M | 8.1 | C2 | UT | — |
| FR-D3 | M | 8.1, 11 | C2 | IT: attach flow — confirm/correct/reject paths; re-attach across ports/sessions; multiple simultaneous attaches | G-1 |
| FR-D3a | M | 8.1 | C2 | UT: scan refuses without confirmed attach; IT: mismatch blocks | G-1 |
| FR-D4 | M | 8.1, 10 | C1 | UT + QY events | — |
| FR-D5 | M | 8.1, 10 | C2 | IT: fault-injection — error storm halts reads, device flagged suspect; UT thresholds; AU waiver events | G-13, G-24 |
| FR-D6 | M | 8.1, 11 | C1/C2 | IT: locate → request → attach → read round-trip | G-1 |
| FR-D7 | M | 8.1, 10.3, 11 | C1/C3 | IT: extract/cat by hash and slug:path; locate prefers CAS | — |
| FR-S1 | M | 8.2, 10 | C2 | IT vs known fixture tree incl. birthtime capture | G-4, G-5, G-10 |
| FR-S2 | M | 8.2 | C2 | UT vs b3sum; FR-V5 sampling | G-20 |
| FR-S3 | M | 8.2 | C2 | CH: kill/unplug mid-scan | G-3 |
| FR-S4 | M | 8.2 | C2 | IT: fault-injection (dmg with bad blocks) | G-24 |
| FR-S5 | M | 8.2 | C2 | UT per format corpus | G-6 |
| FR-S6 | M | 8.2 | C2/C4 | UT + QY junk report | G-11 |
| FR-S7 | M | 8.2 | C2 | IT: fixture bundles | G-8, OR-4 |
| FR-S8 | S | 8.2 | C2 | UT | OR-3 |
| FR-S9 | S | 8.2 | C2 | IT | — |
| FR-S10 | C | 8.2 | C2 | IT + storage-cost check | OR-5 |
| FR-S11 | M | 8.2, 12.1 | C2/C4 | UT pattern corpus (wallets, keys, keyrings, vaults); IT: sensitive fixture routes to sensitive/, overrides skip | OR-7 |
| FR-S12 | M | 8.2, 12.4 | C2 | IT: fixture HFS+ and APFS TM trees detected as protected instances | G-18, OR-8 |
| FR-I1 | M | 8.3 | C3 | IT: hash-verify staged objects | G-12 |
| FR-I2 | M | 8.3 | C3 | QY: staged-completeness query | — |
| FR-I3 | M | 8.3 | C3/C6 | UT: no deletion path; cleanup refused unless archived | — |
| FR-I4 | M | 8.3 | C3 | CH: kill mid-copy; no partial staged | — |
| FR-I5 | S | 8.3 | C3 | IT: destination-unavailable scenario | — |
| FR-I6 | M | 8.3 | C1 | AU: snapshot exists nightly | NFR-5 |
| FR-I7 | M | 8.3, 12.2 | C3 | IT: preflight across dissimilar destination mounts; fault cases; EXDEV detection | G-16, G-17 |
| FR-I8 | M | 8.3, 10.3 | C3/C5/C8 | IT: apply/watch refuse on cross-device destination; rename observed (same inode) | G-17 |
| FR-Q1 | M | 8.4, 10 | C1 | UT views | — |
| FR-Q2 | M | 8.4 | C1 | QY on 10-drive corpus | — |
| FR-Q3 | M | 8.4 | C1 | UT views | — |
| FR-Q4 | S | 8.4 | C1/C4 | UT | — |
| FR-Q5 | C | 8.4 | C1 | UT | — |
| FR-C1 | M | 8.5, 12.1 | C4 | MR: taxonomy sign-off | — |
| FR-C2 | M | 8.5 | C4 | UT rules + QY coverage ≥80% | G-11 |
| FR-C3 | M | 8.5 | C4 | IT: label-free M2 gate (selection rule-agreement on the decidable subset + FR-C2 coverage + taxonomy-fit + structural zero-unreviewed-skip + NFR-7 projection) on a live local endpoint | G-21, OR-6 |
| FR-C4 | M | 8.5 | C4 | UT schema-validated outputs | — |
| FR-C5 | M | 8.5, 10 | C4 | AU input_digest coverage | — |
| FR-C6 | S | 8.5 | C4 | IT pilot w/ local vision model | OR-5, OR-6 |
| FR-C7 | S | 8.5 | C4 | IT: correction → improved batch | — |
| FR-C8 | C | 8.5 | C4 | UT run-cap enforcement | G-21 |
| FR-C9 | M | 8.5, 8.6.1, 10 | C4 | UT rules; IT: machine-backup fixture — app data kept, OS/apps skipped; QY skip manifest | G-11, OR-6 |
| FR-C10 | M | 8.5, 12.1, 12.4 | C4/C5 | IT: fixture TM set — zero skips inside; latest/ matches newest snapshot; every superseded version present exactly once; manifests reconstruct each snapshot (hash-checked) | G-18, OR-8 |
| FR-P1 | M | 8.6, 12.2 | C5 | UT: determinism, collision rules | G-9 |
| FR-P2 | M | 8.6 | C5 | MR: review pack usability | — |
| FR-P3 | M | 8.6 | C5 | IT: rename observed for first placement, copies re-hashed for rest | G-17 |
| FR-P4 | M | 8.6 | C5 | CH: kill mid-apply | — |
| FR-P5 | M | 8.6 | C5 | AU: no source-mount access in plan/apply | — |
| FR-P6 | S | 8.6 | C5 | IT: taxonomy-change migration | — |
| FR-P7 | M | 8.6, 12.2 | C5/C8 | IT: earliest birthtime/mtime restored per platform capability; catalog fallback verified | G-5 |
| FR-V1 | M | 8.7 | C5 | IT | — |
| FR-V2 | M | 8.7 | C6 | IT full sweep on fixture archive | — |
| FR-V3 | M | 8.7, 10 | C6 | QY: v_unaccounted = 0 rows; MR report | — |
| FR-V4 | M | 8.7 | C6 | IT: gate refuses when V3 fails | — |
| FR-V5 | S | 8.7 | C6 | UT sampler | — |
| FR-V6 | M | 8.7, 14 | C6 | AU runbook + cron; IT damage-detection drill | DD-9 |
| FR-F1 | M | 8.8, 12 | C4/C5 | IT EXIF corpus incl. missing/garbage dates | G-5, G-6 |
| FR-F2 | M | 8.8 | C5 | IT pairing corpus (RAW+JPEG, Live Photos) | G-7 |
| FR-F3 | C | 8.8, 13 | C7 | IT (if opted in): library visible; pg_dump lands in `_meta/` | G-19 |
| FR-F4 | S | 8.8 | C7 | MR curation session | OR-1 |
| FR-F5 | C | 8.8 | C2/C4 | IT fixture .photoslibrary | OR-4 |
| FR-R1 | M | 8.9 | C1 | IT | — |
| FR-R2 | M | 8.9 | all | AU log completeness | — |
| FR-R3 | S | 8.9 | C6 | MR | — |
| FR-R4 | M | 8.9, 10 | C1 | UT events | — |
| FR-W1 | M | 8.10 | C8 | IT: drop during downtime → picked up by startup rescan; event + polling paths | G-23 |
| FR-W2 | M | 8.10, 10.5 | C8 | IT: end-to-end drop → archive; duplicate → _duplicates/; junk → _rejected/; low-confidence → review queue | G-23 |
| FR-W3 | M | 8.10 | C8 | AU digest completeness; UT policy gates | — |
| FR-W4 | M | 8.10 | C8 | CH: kill watcher at every step; invariant "file in exactly one place" holds | G-23 |
| FR-W5 | S | 8.10 | C8 | IT hint-directory placement | — |
| FR-W6 | S | 8.10 | C8 | IT: --once drain; lock interplay with apply | — |
| NFR-1 | M | 9 | C2 | AU + mount-flag preflight test | G-2 |
| NFR-2 | M | 9 | all | CH suite (scan/ingest/apply/watch) | — |
| NFR-3 | M | 9 | C2/C3 | BM vs raw `b3sum` + `cp` baseline | — |
| NFR-4 | M | 9 | C1 | BM synthetic 10M-row catalog | — |
| NFR-5 | M | 9 | C1 | CH + restore drill | — |
| NFR-6 | M | 9 | C5 | MR: browse archive w/o tool on a second OS | — |
| NFR-7 | S | 9 | C4 | label-free M2 gate: NFR-7 projection from measured tokens/s (alongside coverage + taxonomy-fit + structural skip-check + selection rule-agreement on the decidable subset) | G-21 |
| NFR-8 | S | 9 | all | IT install-from-scratch | — |
| NFR-9 | C | 9 | C2 | IT overnight multi-drive scan | G-3 |
| NFR-10 | M | 9, 7.1 (DD-9), 12.2, 14 | C3/C5/C6 | IT matrix on ≥3 destination FS types; MR portability review | G-16, G-17 |
| NFR-11 | M | 9, 7.2, 8.5 | C4 | UT mock-provider contract; IT ≥2 real local adapters, identical catalog effects | G-21, OR-6 |
| NFR-12 | M | 9, 7.1 (DD-11) | all | CI: UT green on macOS/Linux/Windows; adapter contract tests; smoke IT | G-2, G-3, G-5 |
| NFR-13 | M | 9, 11.1 | C2/C3 | IT ≥3 simultaneous volumes; BM scaling ≤1.3× slowest drive | — |

Reverse coverage: every goal maps to requirements — G1→{FR-S4,S6,C9,V3,V4},
G2→{DD-2,FR-I*,FR-P5}, G3→{FR-C1,§12,NFR-6}, G4→{FR-S2,Q1,Q2,I1},
G5→{NFR-1,DD-5,DD-7,FR-D3/D3a,FR-D5,FR-V4}, G6→{FR-W1..W6,FR-I8},
G7→{DD-10,NFR-13,§11.2,FR-I8}. No orphan requirements; no uncovered goals.

### 17. Gotchas register (known sharp edges, from research + design analysis)

- **G-1 — FAT32/exFAT volumes and optical discs may lack stable UUIDs.** Volume UUIDs can be
  absent or regenerate on reformat; two sticks can share labels ("UNTITLED"); DVDs have only
  a volume label and mastering timestamps. Mitigation: fs-signature fallback + mandatory
  physical description (FR-D1), and — decisively — identification is a mandatory *human*
  act on every attach (FR-D3): automation only proposes, so UUID instability can mislabel a
  suggestion but never the record. Never key anything on mount path (`/Volumes/NAME`
  collides and macOS appends " 1").
- **G-2 — True read-only mounting is awkward everywhere.** macOS: no universal `-o ro` for
  every FS (NTFS is read-only by default but HFS+/FAT mount rw; `diskutil mountOnly`
  variants where supported). Linux: `mount -o ro` is reliable but auto-mounters may get
  there first. Windows: per-volume write-protect is inconsistent. Mitigation: platform
  adapter applies the best available mechanism, preflight warns otherwise, and NFR-1's
  guarantee is enforced in code (no write syscalls) rather than trusted to the mount.
  Indexers may still dirty the drive (macOS: `mdutil -i off`; accept benign OS writes).
- **G-3 — Sleep, USB power management, and permissions differ per OS.** Multi-hour scans die
  to idle sleep (macOS `caffeinate -dims`; Linux `systemd-inhibit`; Windows
  `SetThreadExecutionState` — via the platform adapter, NFR-9) and external-drive
  spin-down. macOS additionally needs Full Disk Access / removable-volume permission granted
  once to the tool's binary, or scans fail with opaque EPERM.
- **G-4 — Filename encoding across a decade of filesystems.** HFS+ stores NFD; others NFC;
  old Windows drives may have CP1252/Latin-1 bytes invalid as UTF-8; ISO9660/Joliet discs
  carry their own naming quirks (G-24). Compare on NFC-normalized text, preserve raw bytes
  (`path_raw`), never round-trip through lossy encodings. Also: path-length and
  illegal-character differences when materializing to the destination — handled by the
  portable naming profile (§12.2), sanitize mapping recorded.
- **G-5 — Timestamps lie, and setting them back is platform-dependent.** FAT mtime has
  2-second granularity and no timezone; copies made with non-preserving tools carry
  copy-date not origin-date; DST/timezone drift between duplicates of the same file is
  common. Rule: EXIF DateTimeOriginal > earliest value among all sightings >
  `date-uncertain/`; FR-P7 applies earliest-wins to creation time as well. Never trust a
  single sighting's mtime (FR-F1). Setting creation time on the destination works on
  macOS/APFS and Windows/NTFS but not most Linux filesystems — hence the mandatory catalog/
  manifest fallback (FR-P7).
- **G-6 — EXIF is missing or garbage on a large fraction of old photos** (scanners, early
  phones, MMS saves, WhatsApp strips metadata). Camera-clock-never-set files cluster at
  1970/2000/2008-01-01. Tier-1 must detect implausible dates; these route to vision/LLM
  assist (FR-C6) or `date-uncertain/`.
- **G-7 — Companion files break silently under content dedup.** Live Photos (HEIC+MOV),
  RAW+JPEG, video+THM, XMP/AAE sidecars: the *pair* is the asset. Two identical JPEGs whose
  RAW siblings differ must not collapse into one placement that orphans a RAW. Planner pairs
  by stem+directory before placement (FR-F2, `companion_group`).
- **G-8 — macOS bundles and app-internal libraries.** `.photoslibrary`/`.aplibrary`
  internals (thumbnails, caches, databases) look like millions of junk files but contain the
  only copy of originals in `Masters/`. Raw recursion misclassifies; bundle-aware handling
  required (FR-S7, FR-F5/OR-4).
- **G-9 — Per-file classification can shred coherent trees.** A code project or album folder
  scattered across `documents/`, `photos/`, `code/` is worse than unclassified. Tree-coherence
  rule (§12.2) places recognized trees atomically.
- **G-10 — Filesystem support is a hard host-OS boundary (NG7).** If the host OS cannot
  mount a volume (e.g. ext3 or vintage HFS on a stock Mac), diskarchiver does not see it —
  the tool ships no drivers and mounts nothing itself. Surface early: `register` records
  fs_type; an unmountable volume goes on a flagged list at registration time (the user may
  choose a different host OS for those drives), not discovered at drive #47.
- **G-11 — "Junk" is a value judgment with tail risk.** `node_modules`, browser caches,
  `Windows/` trees from ad-hoc machine backups are 90%+ of file *count* on some drives; but
  old machine backups also hide the only copy of a user's `Documents/`. Junk rules exclude
  by *path pattern within recognized system trees*, never by extension alone, and everything
  stays catalogued (FR-S6) so exclusions are reviewable and reversible (FR-V3 cites them).
  Two absolute carve-outs: sensitive hits (FR-S11) and Time Machine trees (FR-C10) are
  never skipped.
- **G-12 — Two read passes per kept byte, unless fused.** Selection-gated ingest (DD-2)
  reads kept bytes twice (hash, then copy) in the worst case; the fused hash+stage pass
  (§11.2) eliminates the second read for rule-confident keeps, and skipped noise is never
  copied at all. Overlap read/hash and read/write with bounded queues within each pass
  (NFR-3); FR-I5 allows the copy pass to run in a later session if needed.
- **G-13 — SMART is best-effort, not guaranteed.** Many USB bridges block SMART passthrough
  (`smartctl -d sat` helps but not always); optical drives and flash sticks expose no
  meaningful health data. FR-D5's read-error/latency monitor is therefore the primary
  failing-drive signal — it works on every medium; SMART is corroboration when available.
  Absence of SMART data is recorded, never treated as "healthy".
- **G-14 — fclones/czkawka-class tools were rejected for the core** (mount-together
  assumption, singleton omission, dev_t cache instability — see RESEARCH.md) but remain
  useful as verification cross-checks on the final archive.
- **G-15 — SQLite over network filesystems is unsafe.** The live catalog stays on the
  workstation's local SSD; only *snapshot copies* go to the destination (NFR-5). Never open
  the WAL DB from two machines.
- **G-16 — CAS holds millions of small files.** Flat directories degrade badly on many
  filesystems (network-mounted destinations especially); the two-level fan-out
  (`<hash[0:2]>/`) keeps every directory small on any destination. FR-I7's throughput probe
  includes a many-small-files sample, since small-file write behavior varies wildly
  across storage stacks.
- **G-17 — No links, ever; rename has one precondition.** Hardlinks/reflinks are banned in
  staging and archive (DD-3): their semantics differ or vanish across filesystems and
  operating systems, and a 2045 reader must see only ordinary files. The price: an object
  placed at N paths occupies N× its size (materialized as destination-local copies), and
  rename materialization requires staging/INGEST/archive on one filesystem — probed hard by
  FR-I7/I8 (a cross-device destination fails preflight rather than silently degrading to
  copy).
- **G-18 — Time Machine folding has sharp edges.** (a) *Catalog scale:* walking an HFS+
  TM store yields the fully expanded view — N snapshots × ~1M paths can add tens of
  millions of `files` rows from one drive; the scanner must recognize already-seen inodes
  (directory-hardlink members, `hardlink-dup` flag) within a scan and reuse their hash
  instead of re-reading, or a 2 TB TM disk reads like 20 TB. (b) *Version identity:*
  `versions/` keys on (path, content), so a renamed file appears as two version lineages —
  accepted; the manifests carry the authoritative mapping. (c) *Per-version metadata:*
  version files deliberately carry that snapshot's timestamps, not the object's earliest
  (FR-C10's exception to FR-P7). (d) Reading APFS-era TM (snapshot mounts) has its own
  access quirks — OR-8.
- **G-19 — Immich DB is curation-critical state.** Faces/people/albums live only in
  Postgres; keep it on storage local to whatever host runs Immich (never a network mount)
  and dumped nightly into `_meta/` (FR-F3). Immich major upgrades occasionally need migration
  care — pin versions, snapshot before upgrade.
- **G-20 — Hash algorithm lock-in.** BLAKE3 everywhere; if git-annex interop is ever wanted
  later, its default backend is SHA-256 — a re-hash of the archive would be required.
  Accepted; catalog schema permits adding a second hash column without migration pain.
- **G-21 — Local-LLM throughput and quality are the Tier-2 bottleneck.** No cloud fallback
  exists (DD-12): classification rate is bounded by workstation tokens/s, and smaller local
  models misclassify more. Mitigations: dedup first (unique objects only), Tier-1 first
  (≥80% target), run estimator + caps (FR-C8), model benchmarking before scale (OR-6),
  and the review queue as the quality backstop (FR-C4).
- **G-22 — Immich external-library + storage-template interaction.** Templates apply to
  *uploaded* assets, not external libraries; since the tree is already organized by this
  tool, external library is correct — but don't later "import" the library into Immich
  uploads or files duplicate into its internal tree.
- **G-23 — INGEST races: files still being written.** A drop may be a slow copy, a browser
  download (`.part` files), or a network transfer; processing it early corrupts nothing
  (hash mismatch on re-check) but wastes work and can archive a truncated file if naive.
  FR-W2's quiescence window + stability re-check before the CAS rename is mandatory; the
  post-rename re-hash is the backstop.
- **G-24 — Optical media misbehave differently.** Scratched discs produce long retry storms
  (minutes per sector) that look like a hang — FR-D5's latency monitor must treat optical
  thresholds separately; multi-session discs and Rock Ridge vs Joliet naming yield different
  views of "the same" disc on different OSes (record which view was read); drives report no
  SMART; and the OS may auto-play/index on insert. Sequential single-reader only (§11.2).

### 18. Open research questions (blocking or shaping future milestones)

Full research briefs for every item below — and for the spec's other undecided parameters
(thresholds, config seeds, LLM design, platform adapter, performance, data-model details,
deferred deployment) — live in `research-briefs/` (see its README for the index). Desk
research completed 2026-07-05 partially answered each item: the *Researched* note records
what is now settled, and *Still open* narrows the question to what only real corpus data,
fixtures, or the actual hardware can close.

- **OR-1 — Near-duplicate photo strategy** (NG3, FR-F4): Is Immich's CLIP-based duplicate
  review sufficient for bursts/edits/re-encodes at ~100k+ photos, or is a pHash pass in the
  catalog worth it? Decide by M4 via a curation session on real data.
  *Researched:* Immich's duplicate detection reuses CLIP smart-search embeddings (one
  `maxDistance` knob, 0.001–0.1) — good on edits and bursts, structurally the wrong signal
  for re-encodes, which a DCT pHash catches (robust to re-compression/resize/format
  conversion, weak on crop/rotate — the two approaches are complementary). Any perceptual
  hash must stay advisory-only (low standalone precision across the literature); a cheap
  `imagehash` pHash/dHash column over FR-S10 thumbnails (~8–16 bytes/asset) is the favoured
  complement if one is needed. *Still open (M4, real data):* per-class prevalence and
  Immich's per-class near-dup recall measured by agreement against EXIF/derivative signals
  (re-encodes of a known original) at ≥50k assets — no hand-labelling — build the
  catalog pHash pass only if re-encode recall <0.7 *and* that class implies >~2% redundant
  `memories/` bytes.
- **OR-2 — Video near-dupes/re-encodes:** same footage at different bitrates/containers is
  invisible to exact hashing. Ship v1 without (exact-only), assess prevalence from catalog
  stats, revisit post-M5.
  *Researched:* the toolbox is settled and confirms the staged plan — the FR-S5 metadata
  heuristic (duration ±1 s + capture date + camera model, differing size/codec/container)
  is the right pure-SQL first filter; czkawka's `vid_dup_finder_lib` is the maintained
  off-the-shelf perceptual cross-check (avoid the unmaintained `videohash`); ffmpeg
  scene/keyframe primitives are the bespoke-fingerprint escalation path only. The v1
  exact-only ship decision stands. *Still open (post-M5):* candidate-family count,
  heuristic precision (manual playback sample), and reclaimable bytes vs the ~1%-of-archive
  materiality bar — published social-media prevalence does not transfer to a personal
  corpus.
- **OR-3 — Containers and email stores** (FR-S8): zip/dmg/mbox/PST — index members? extract?
  keep whole? Depends on prevalence (measure in M1). Email likely deserves its own
  mini-pipeline (mbox → per-message index) if volumes are significant.
  *Researched:* zip member listing is genuinely cheap (central-directory read only; works
  even on encrypted archives; ZIP64-safe) — capture it as a scan signal now; tar/tgz
  listing requires a full sequential scan, so "index members where cheap" holds for zip
  and not tar. Every email-store format reduces to per-message granularity with maintained
  tooling (stdlib `mailbox` for mbox/Maildir, `readpst`/`pypff` for PST/OST, `zipfile` for
  OLM, `emlx` trivial), so the mini-pipeline is technically low-risk if triggered. The
  extraction failure surface (AES-encrypted zips, RAR licensing, corrupt/nested/multi-GB
  containers) is well characterized and confirms whole-keep as the safe v1 default.
  *Still open (M1):* per-class prevalence, bytes, and per-drive concentration from the
  catalog; whether email-store bytes cross the mini-pipeline materiality bar; DMG
  installer-vs-backup discrimination needs member enumeration, not outer metadata.
- **OR-4 — iPhoto/Aperture/Photos library extraction** (FR-F5): library formats differ by
  era; originals vs edited versions; face tags trapped in proprietary DBs. Research existing
  extractors (e.g. osxphotos — actively maintained and purpose-built) before writing anything.
  *Researched:* `osxphotos` (actively released; `--library` targets any bundle, not just
  the system library) is the primary extractor for modern `.photoslibrary` — originals +
  edited versions, Live-Photo pairing, EXIF/date restoration, faces/albums/keywords. Its
  iPhoto support is limited (only 9.6.1 tested) and Aperture and pre-bundle iPhoto are
  **not** supported — those eras get a deterministic raw-folder fallback (`Masters/` /
  `Originals/` + exiftool; edits are stored separately, so the masters tree *is* the
  originals). `Photos.sqlite` schemas are macOS-version-locked (osxphotos lags brand-new
  macOS), and the full-fidelity path is macOS-only (G-10). *Still open (M4):* fixture
  validation per era (dates + Live-Photo pairing on real libraries) and the bundle-whole
  vs extracted-members reconciliation against FR-S7 atomicity, FR-S2 dedup, and G1.
- **OR-5 — Thumbnail sidecar cost/benefit** (FR-S10, FR-C6): storage (~10–50 GB), scan-time
  cost, vs. classification quality for EXIF-less images with a local vision model. Pilot in
  M2.
  *Researched:* cost mechanics are settled — embedded EXIF/RAW/HEIC thumbnails extract
  metadata-only via exiftool (near-free) and video keyframes take <100 ms via ffmpeg
  fast-seek; but the EXIF-less benefit population (stripped JPEGs, PNGs, screenshots)
  mostly carries no embedded preview and needs full decode + downscale, so the real CPU
  cost falls exactly on the images the feature exists for. At ~10–30 KB/thumbnail, 3–5 M
  kept images ≈ 45–75 GB — at or above the estimate. Small local VLMs are reliable for
  *coarse* type triage (photo vs screenshot vs scan vs meme; ~18–25% error on fine labels),
  so the benefit is directionally positive for routing G-6 images out of `date-uncertain/`;
  the sidecar also double-serves an OR-1 pHash pass. *Still open (M2 pilot):* measured
  bytes/object and full-decode ms/object on the real corpus, and the vision accuracy delta
  with the OR-6-chosen model, converted to review-queue items avoided.
- **OR-6 — Local model selection & throughput validation** (FR-C3, NFR-7, NFR-11):
  benchmark classification quality vs tokens/s across candidate local models (text and
  vision tiers) via a live-corpus, label-free gate using the deterministic Tier-1 rule verdict
  as pseudo-ground-truth (selection rule-agreement on the decidable subset) plus taxonomy-fit
  for placement — no hand-labelled set. `selection_skip_min_confidence` is calibrated from the
  selection rule-agreement reliability curve; `placement_min_confidence` stays at the
  conservative default (misplacements are cheap and recoverable, FR-P6). Validates the NFR-7
  wall-clock ceiling and picks the model mix per task (e.g. small fast model for text
  triage, vision-capable model for FR-C6). Gate for M2 completion.
  *Researched:* the shape is settled and sobering — single-stream 7B Q4 generation on
  base/Pro Apple Silicon runs ~14–50 tok/s (a 3B ≈2× that; prefill 5–15× higher);
  grammar/schema-constrained decoding (GBNF, Ollama `format`) makes structural output
  failures rare (retry budget single-digit %); vision is 1–2 orders of magnitude costlier
  per object than text. Illustrative arithmetic: at N≈4 M Tier-2 objects the ~2-week NFR-7
  ceiling is breached ~3–13× on single-stream text alone — meeting it requires stacking
  levers: Tier-1 coverage well above 80%, a 3B text model, shared-prefix/KV caching,
  modest bounded concurrency, and vision restricted to a small subset. *Still open (this
  IS the M2 gate):* measured tok/s under the real batched pattern, per-stage accuracy from
  the label-free live-corpus gate (selection rule-agreement vs the Tier-1 rule + taxonomy-fit
  for placement), confidence calibration (feeds Q-2), malformed/retry rates per
  provider, and vision s/image on the actual workstation — the gate passes only if a
  chosen mix holds both review-acceptable accuracy and the NFR-7 projection; otherwise
  the trade (relax NFR-7, raise Tier-1 coverage, or accept a larger queue) is documented,
  never silently passed.
- **OR-7 — Sensitive-detection recall** (FR-S11): how much secret material hides beyond the
  seed patterns (renamed wallets, seed phrases inside notes/photos, encrypted containers)?
  Evaluate entropy-based and LLM-assisted detection on real M1 data; tune
  `config/sensitive.yaml`; false-negative cost is high, false-positive cost is just a file
  in `sensitive/`.
  *Researched:* the detector stack is settled — TruffleHog v3 (filesystem source, live
  key-verification off: dead/old keys are wanted) and gitleaks (`--no-git`) with
  deliberately loose entropy floors (≈3.5 bits/char base64 / 2.5 hex — recall-first,
  precision is cheap by design); BIP39 detection = runs of 12–24 words from the 2048-word
  list with checksum validation, *retaining* checksum-failing candidates (OCR'd
  photos-of-paper break the checksum); renamed `wallet.dat` needs Berkeley-DB magic bytes,
  not filenames; Ethereum keystore JSON is precisely fingerprintable (`UTC--*` name +
  `"crypto"…"ciphertext"` content); VeraCrypt-class containers are heuristic-only by
  design — flag "encrypted-container, review" rather than auto-`sensitive/`; an
  LLM-assisted contextual pass over small text files is feasible (~93% recall reported in
  the literature). `config/sensitive.yaml` is authorable today from these findings
  (research-briefs/B2 Q-14 gives the layered structure) — this unblocks M1. *Still open
  (M1/M2):* seed-only recall hand-audit on real data, incremental recall of the
  entropy/BIP39/LLM layers, and wallet-app data paths verified against real installs.
- **OR-8 — Time Machine access mechanics** (FR-S12/FR-C10): HFS+ TM directory-hardlink
  walking is straightforward but slow; APFS-era TM stores snapshots that need mounting to
  enumerate — confirm read strategy per macOS version, and what (if anything) is readable
  when a TM disk is attached to Linux/Windows hosts (NG7 applies: host-OS-readable only).
  *Researched:* mechanics settled for both eras. HFS+ TM implements sharing via directory
  hardlinks (`.HFS+ Private Directory Data` indirection); the scan algorithm is a per-scan
  `(st_dev, st_ino)` seen-set that descends a directory hardlink (`st_nlink > 1` on a dir)
  only on first sighting and reuses hashes on repeats — reading unique bytes ~1×, defeating
  the G-18(a) 20× over-read (which is real and documented; this closes the Q-30 design).
  APFS-era TM (destination disks from macOS 11 Big Sur) stores real APFS snapshots,
  invisible until mounted: enumerate with `diskutil apfs listSnapshots`, mount read-only
  with `mount_apfs -s` (requires root + Full Disk Access; `tmutil` is too limited) — so
  inode-reuse applies to HFS+ only and the scanner branches on the FR-S12 variant.
  Cross-OS: Linux HFS+ dir-hardlink walking is unreliable, `apfs-fuse` is experimental,
  Windows options are commercial/read-only — **TM disks are macOS-attach-only**, confirmed
  as a campaign rule. One `tree_instances` row per machine+snapshot holds for both eras.
  *Still open (M1 fixtures):* empirical ~1× read-amplification on a real multi-snapshot
  HFS+ store, snapshot-mount/privilege behaviour across in-scope macOS versions, and
  driving a verified FR-C10 fold from the enumeration output.
- **OR-9 — Legal/estate durability** (stretch): document a "reading the archive in 2045"
  runbook in `_meta/` — formats chosen are open, but note which need care (HEIC, proprietary
  RAW) and whether transcode-on-archive policies are wanted for the most precious subset.
  *Researched:* the format-risk verdicts are in. HEIC is a genuine 20-year risk
  (patent-encumbered HEVC core, absent from the LoC recommended still-image formats);
  proprietary RAW obsolescence is a first-class LoC-stated risk, worst for orphaned-vendor
  extensions. The additive-only answers (respecting NG2 — originals always kept): HEIC →
  JPEG at q≈92–100 with an exiftool tag copy, and RAW → DNG (LoC-blessed, open patent
  grant, can embed the original; LibRaw→TIFF as the fallback for orphaned formats — dcraw
  is abandoned). Heir verification is a solved cross-platform problem (hashdeep audit
  mode; `b3sum --check`) — ship a SHA-256 manifest alongside BLAKE3 for maximum 2045 tool
  availability (G-20). Runbook contents are fully specified by LoC/Paradigm
  personal-archiving guidance, including instructing the heir to replicate (NG5 means the
  archive is sole-copy). *Still open (post-M5):* the non-expert runbook usability test on
  a fresh OS, the format-risk register built from the real catalog's format histogram,
  measured quality/metadata retention of the transcodes on real files, and the
  precious-subset scoping (curated `memories/` vs user-flagged).

### 19. Glossary

| Term | Meaning |
|---|---|
| **Object** | Unique content, identified by BLAKE3-256 |
| **Sighting** | One (drive, path) occurrence of an object (`files` row) |
| **CAS / staging** | Content-addressed store on the destination (same filesystem as the archive) holding one copy of every keep-selection object pre-archive; drained by rename at `apply` |
| **INGEST** | Drop directory at the destination monitored by the watcher (C8); files placed there are processed into the archive continuously |
| **Watcher** | The `watch` service implementing ongoing ingest (§8.10) |
| **Tier-1 / Tier-2** | Deterministic-rules / local-LLM classification passes |
| **Selection** | Per-object keep/skip verdict (FR-C9), decided after indexing, before ingest; approved skips are what retirement cites |
| **Placement** | Second classification stage: taxonomy category + destination path for kept objects |
| **Sensitive** | Object flagged as wallet/key/credential material (FR-S11); always kept, always placed under `sensitive/` |
| **Plan** | Reviewed, approved mapping object → archive path |
| **Retirement** | Evidence-gated release of a source drive (FR-V3/V4) |
| **Novelty** | Bytes on a drive not seen on any previously scanned drive |
