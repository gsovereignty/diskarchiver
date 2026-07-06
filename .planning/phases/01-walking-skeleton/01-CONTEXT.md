# Phase 1: Walking Skeleton (M0) - Context

**Gathered:** 2026-07-06
**Status:** Ready for planning

<domain>
## Phase Boundary

A read-only, resumable, crash-safe scanner that turns a **physically-identified** drive
into a BLAKE3 catalog — gated by mandatory human drive identification (FR-D1/D2/D3/D3a) and
drive-health monitoring (FR-D5), with a global `status` view (FR-R1) and full JSONL + `events`
logging (FR-R2). Delivers the SPEC §15 M0 milestone: `register` → `attach` → `scan` → `status`
against real drives, with kill -9 resumability everywhere (NFR-2) and no write path to a source
(NFR-1), sustaining sequential read speed with ≥2 drives concurrent (NFR-3/NFR-13).

**In scope (M0 requirements):** FR-D1, FR-D2, FR-D3, FR-D3a, FR-D5, FR-S1, FR-S2, FR-S3, FR-S4,
FR-S5, FR-R1, FR-R2, NFR-1, NFR-2, NFR-3. Optional/stretch: NFR-9 (sleep-inhibit + completion notify).

**Explicitly NOT this phase:** disposition/keep-skip (FR-C9, Phase 2), CAS/ingest (FR-I*, Phase 2),
dedup queries (FR-Q*, Phase 2), nightly catalog snapshot (FR-I6, Phase 2), classification (Phase 3),
archive materialization (Phase 4). M0 scanning is workstation-local; no destination/CAS yet.
</domain>

<decisions>
## Implementation Decisions

### CLI surface & attach flow
- **D-01:** Flat top-level verbs — `diskarchiver register <path>`, `attach <path>`, `scan <slug>`,
  `status [slug]`. Matches the verbs named in ROADMAP success criteria; simplest for a single-user tool.
- **D-02:** Attach identity confirmation (FR-D3) is an **interactive prompt** that shows the proposed
  catalog match + identity signals (VolumeUUID, label, fs, capacity) and offers confirm / correct / new;
  a `--confirm <slug>` flag bypasses the prompt for scripting. Interactive is the safe default.
- **D-03:** The permanent human slug (FR-D2) is **auto-suggested** from label + media class
  (e.g. `blue-usb-32g`) and **user-editable** at register time; tool validates uniqueness.
- **D-04:** Physical-label output (FR-D2) is a **plain stdout suggestion** — slug + short catalog ID +
  a one-line "write this on the sticker" string. No label files/HTML in M0 (rich certs are M5, FR-R3).

### status output
- **D-05:** Default rendering is a **plain aligned table**; a `--json` flag emits machine-readable output.
  No `rich`/TUI dependency (stays within the locked §7.2 stack); greppable and SSH-friendly.
- **D-06:** Running-scan progress uses **live per-drive progress bars when stdout is a TTY**, with an
  **automatic fallback to periodic per-drive summary lines** (throughput/files/bytes/errors) when output
  is not a TTY — i.e. piped, redirected, or an unattended/detached session (NFR-9). This keeps concurrent-
  drive scans (NFR-13) and logs readable without redraw fragility. *(User chose bars over periodic-lines;
  the non-TTY fallback is the guard that reconciles that choice with concurrent/detached scanning.)*
- **D-07:** Two views ship in M0 — `status` (fleet dashboard) and `status <slug>` (one drive's counts,
  health, last-scan summary, recent events). Both are cheap catalog queries.
- **D-08:** Health flags (FR-D5/FR-R1) get a **dedicated column always shown + a prominent top banner**
  whenever any drive is suspect/failing or carries an unwaived read-error manifest. A fault must be hard to miss.

### Health-halt & waiver posture
- **D-09:** Ship the **full two-profile health monitor now** — `default` (rotational/flash) and `optical`
  (latency/timeout-dominated retry-storm detection) — using the B1/Q-1 researched default values, baked in.
  Optical is the G-24 sharp edge and DVDs are in M0 scope. Absolute numbers are **validated against real
  drives within this phase** (Q-1 acceptance: zero false-positive halts on healthy drives; bounded halt on
  injected-failure / scratched-optical).
- **D-10:** `--accept-risk` is a **session-scoped, event-logged waiver** — it raises thresholds / suppresses
  the halt for that attach session only; a fresh attach re-arms full monitoring (never a permanent per-drive
  disable). Matches B1/Q-1 recommendation.
- **D-11:** SMART unavailable at attach (Prolific bridges, optical, flash — B4/Q-23) → **warn + continue**,
  recorded as tri-state `smart=unavailable` (**never** mapped to "healthy", G-13). The read-error/latency
  monitor is the always-available primary signal. No block/ack required (≈half the carousel has no SMART).
- **D-12:** A health fault mid-scan **halts only the faulting drive's pipeline** and flags it `suspect`;
  other concurrent drives keep scanning (NFR-13 "one slow/bad drive never stalls another").

### Scan resume & config
- **D-13:** **Resume mechanics (LOCKED):** the catalog *is* the checkpoint — no separate cursor artifact.
  Files commit in batches (§11.1: 500 rows / 5 s) inside atomic WAL transactions; a row is written only
  after full hash + size are computed (partial is never recorded as complete). Uniqueness `UNIQUE(drive_id,
  relpath, scan_gen)` with `INSERT … ON CONFLICT DO UPDATE` makes duplicate rows structurally impossible.
  Resume **re-walks** the tree (cheap stat pass) and skips any path already having a `hash IS NOT NULL` row
  (or a recorded error) for the current generation — re-hashing (the expensive I/O) is what's avoided.
  Re-walk chosen over a saved cursor: no second stateful artifact that can desync from the catalog.
- **D-14:** **Re-scan / resume semantics:** crash resume is **automatic and transparent** — if a drive has
  an *incomplete* scan record, `scan <slug>` continues that generation (skip already-hashed, no re-read;
  satisfies NFR-2). A `scan` on a drive with **no incomplete scan opens a new generation and reads it fully**
  (genuine re-verification). No silent no-op, no `--rescan` flag; the tool branches purely on whether an
  incomplete scan record exists for the drive. *(Reconciles the user's "always new generation" preference
  with the NFR-2 no-duplicate-work guarantee.)*
- **D-15:** One TOML config exposes **catalog path + health threshold profiles + pipeline params**
  (concurrency/buffer/commit-batch) — because health (Q-1) and pipeline (Q-6) values must be tuned against
  real drives *this phase*. Researched defaults are **baked in**, so the tool runs with no config file present.
- **D-16:** Config location: default `./diskarchiver.toml` (working dir), overridable with `--config <path>`.
  M0 catalog is workstation-local (destination/CAS arrives in M1), so working-dir config fits.

### Claude's Discretion
- Exact catalog schema for M0 (subset of SPEC §10): the M0 tables needed are `devices`, `drives`/volumes,
  `files`, `events`, and a `scans`/scan-generation record. Follow SPEC §10 column definitions; add a
  `scan_gen` discriminator and the `UNIQUE(drive_id, relpath, scan_gen)` constraint per D-13.
- Content-signal extraction depth in M0 (FR-S5: MIME sniff via `puremagic`, EXIF/QuickTime via exiftool,
  text-encoding sniff) — batching strategy against exiftool and which signals are inline vs deferred are
  planner/researcher calls, provided every signal is captured so classification never needs the source drive.
- Per-OS read-only mount enforcement (NFR-1/DD-5): macOS `diskutil mount readOnly`; the code-level
  no-write-syscall guarantee is primary everywhere (per B4/Q-22 for the Windows adapter). Linux/Windows
  adapters are structurally present; full parity is an M6/NFR-12 concern.
</decisions>

<canonical_refs>
## Canonical References

**Downstream agents MUST read these before planning or implementing.**

### Normative contract (READ FIRST)
- `SPEC.md` — the full normative contract. Directly relevant M0 sections:
  - §7.1 (DD-1 SQLite catalog, DD-4 BLAKE3-256, DD-5 copy-never-move, DD-10 multi-volume, DD-11 platform adapter)
  - §7.2 (locked tech stack: Python 3.13, `blake3`, `exiftool`/PyExifTool, `puremagic`, `click`, stdlib `sqlite3` WAL, smartmontools, `ThreadPoolExecutor`, `uv`)
  - §10 (catalog schema — `devices`, `drives`, `files`, `events`, `tree_instances`; `files.flags`, nullable `files.hash`, `files.error`)
  - §10.2 (full-re-hash-regardless rule + the within-scan hardlink-reuse exception)
  - §11.1 (pipeline: reader stage, 128 MiB buffer, 500-file/5-s commit batch, hash pool, >8 MiB multithread cutoff)
  - §11.2 (copy-avoidance / fused hash+stage)
  - §15 (M0 milestone definition + gate)
  - §16 (requirement → verification-method matrix)

### Requirements & roadmap
- `.planning/REQUIREMENTS.md` — M0 requirement text (FR-D1/D2/D3/D3a, FR-D5, FR-S1–S5, FR-R1/R2, NFR-1/2/3), stable IDs aligned to SPEC.
- `.planning/ROADMAP.md` §"Phase 1" — goal + 5 success criteria (the phase gate).
- `.planning/PROJECT.md` — goals G1/G2/G5/G7, DD-1..DD-12 key decisions, scale envelope, out-of-scope.

### Research briefs (recommended defaults for M0 gray areas — read before planning the relevant task)
- `research/B1-thresholds.md` §Q-1 — drive-health thresholds: two profiles (`default`/`optical`), SMART attributes, `--accept-risk` behavior, 30 s single-read timeout, optical retry-storm signature. **Ship defaults, validate on real drives.**
- `research/B1-thresholds.md` §Q-6 — pipeline concurrency/buffer/commit-batch starting defaults (flash readers, 128 MiB buffer, 500/5 s batch, BLAKE3 multithread cutoff, hash-pool = performance-core count).
- `research/B4-platform-adapter.md` §Q-22 — Windows read-only enforcement: code-level no-write-syscall guarantee is **primary**; OS attribute is advisory.
- `research/B4-platform-adapter.md` §Q-23 — SMART-over-USB probe order + tri-state (`passed`/`prefail`/`unavailable`); Prolific unsupported → `unavailable`; per-attempt timeout.
- `research/B4-platform-adapter.md` §Q-24 — per-OS volume identity signals (macOS `diskutil VolumeUUID`; Linux `ID_FS_UUID` + `ID_SERIAL_SHORT`; Windows VSN + Volume GUID + hw serial); no-UUID fallback = fs-signature + physical sticker.
- `research/B4-platform-adapter.md` §Q-21 — birthtime read at scan (FR-S1) per OS (setting is an M3 concern).
- `research/B6-data-model.md` §Q-30 — in-scan inode-reuse (`(st_dev, st_ino)`) for HFS+ Time Machine; feeds resume-rebuild-from-committed-rows. *(TM detection itself is M1; the intra-scan seen-set + hardlink-dup flag touches M0 scan mechanics.)*
- `research/B5-performance.md` — NFR-3/NFR-13 throughput & multi-volume scaling benchmarks (not yet read in discussion; researcher should consult for the perf-gate method).
- `research/README.md` — M0-gated open items: Q-1, Q-23, Q-31 (M1), Q-6/Q-26 throughput tuning.

### Config seeds (present, authored)
- `config/taxonomy.md`, `config/categories.yaml`, `config/junk.yaml`, `config/bundles.yaml` — not consumed in M0
  (disposition/classification are Phase 2/3) but define the versioned-config pattern the M0 TOML should align with.
</canonical_refs>

<code_context>
## Existing Code Insights

### Reusable Assets
- **Greenfield** — no source code yet. First phase establishes the package skeleton (`uv` project),
  the `Platform` adapter interface (DD-11), the catalog module (stdlib `sqlite3`, WAL, raw SQL), and the
  `click` CLI entrypoint.

### Established Patterns
- **Versioned YAML config** already modeled in `config/*.yaml` — the M0 TOML and any threshold config should
  follow the same "catalog-versioned, user-editable" ethos.
- **Platform abstraction (DD-11):** all OS-specifics (volume identity, SMART query, read-only mount,
  FS-event/birthtime) behind one `Platform` interface; the pure-portable core never calls OS APIs directly.

### Integration Points
- Catalog schema is the contract every later phase builds on — M0 must lay `devices`/`drives`/`files`/`events`/
  `scans` per SPEC §10 so Phase 2's disposition/CAS extends rather than migrates it.
</code_context>

<specifics>
## Specific Ideas

- The four accepted CLI/UX previews (attach confirm prompt, status table + suspect banner, `--accept-risk`
  waiver line, `scan` resume/new-gen branch) captured in the DISCUSSION-LOG are the concrete target ergonomics.
- User explicitly wants **live progress bars** (not periodic lines) as the interactive experience — the
  non-TTY fallback (D-06) is the reconciliation, not a substitute.
- User explicitly rejected a silent "no-op if already scanned" — every explicit scan must *do* something
  (resume or fresh generation), see D-14.
</specifics>

<deferred>
## Deferred Ideas

- **NFR-9 (unattended sleep-inhibit + completion notification)** — optional/stretch for M0; pull in only if
  cheap alongside the non-TTY progress fallback (D-06), else defer.
- Rich HTML reports / printable retirement certificates — Phase 6 (M5, FR-R3).
- Nightly `catalog.sqlite` snapshot (FR-I6) and its Backup-API mechanism (B6/Q-31) — Phase 2 (M1).
- Disposition, CAS/ingest, dedup queries — Phase 2 (M1).
- Full Linux/Windows platform-adapter parity + cross-OS CI — Phase 7 (M6, NFR-12).

None of the above were scope creep during discussion — discussion stayed within M0.
</deferred>

<plan_phase_resolutions>
## Plan-Phase Open-Question Resolutions (2026-07-06)

Resolved during `/gsd-plan-phase 1` after `01-RESEARCH.md` surfaced four open questions. These are
binding on the planner and downstream phases.

- **R-OQ1 — Catalog uniqueness (reconciles LOCKED D-13 with SPEC §10):** The catalog uses SPEC §10's
  `UNIQUE(drive_id, path)` — **one latest-observation row per path**, superseded rows go to
  `files_history` per §10. D-13's *intent* is honored (idempotent upsert via
  `ON CONFLICT(drive_id, path) DO UPDATE`, catalog-as-checkpoint, no cursor artifact, structurally
  impossible duplicate rows). Generation is carried by `scan_id`/generation on the `scans` row
  (NOT part of the uniqueness key). Resume skips paths whose row has `scan_id = current AND
  hash IS NOT NULL` (or a recorded error); a fresh re-scan (D-14) opens a new `scans` row and
  re-hashes. **D-13's literal `UNIQUE(drive_id, relpath, scan_gen)` is superseded** — no
  multiple-generation rows, no §10.4 migration, `v_unaccounted`/dedup remain §10-shaped.
- **R-OQ2 — `files` columns:** Create the **full SPEC §10 `files` column set now**, with M1+-only
  columns (`tree_instance_id`, `companion_group`, `bundle_root`, etc.) present but NULL in M0, so
  Phase 2 *extends* rather than *migrates*. Keep `idx_files_hash(hash, drive_id, size)` from day one.
  Defer the M1+ tables (`files_history` may be created empty, `tree_instances`, `objects`,
  `classifications`, `plans`, `plan_items`, `exclusions`) and M1+ views.
- **R-OQ3 — RO-mount failure:** Attempt `diskutil mount readOnly` best-effort; on failure or an
  already-rw auto-mount, **warn in preflight and proceed** (record `enforced_by='code-only'` on the
  attach event). NFR-1 is guaranteed by the code-level no-write-syscall audit regardless — do NOT
  block `scan` on RO-mount failure.
- **R-OQ4 — NFR-9 sleep-inhibit (pulled INTO M0):** Wrap `scan` in `caffeinate -dims` via the platform
  adapter (de-risks the weeks-long unattended campaign, A5). The **completion-notification** half of
  NFR-9 stays deferred.

**Environment action (from RESEARCH Environment Availability):** `smartctl` is NOT installed —
`brew install smartmontools` is required before the FR-D5 SMART-at-attach path (and its fault-injection
test) can be exercised. The read-error/latency monitor (primary health signal) does not depend on it,
so the phase is not blocked. Python 3.13 comes from `uv` (system is 3.11.6).
</plan_phase_resolutions>

---

*Phase: 1-Walking Skeleton (M0)*
*Context gathered: 2026-07-06*
*Open questions resolved: 2026-07-06 via /gsd-plan-phase*
