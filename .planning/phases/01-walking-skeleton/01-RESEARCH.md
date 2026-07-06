# Phase 1: Walking Skeleton (M0) - Research

**Researched:** 2026-07-06
**Domain:** Read-only resumable drive scanner → BLAKE3 SQLite catalog (Python 3.13 CLI, macOS-primary, platform-abstracted)
**Confidence:** HIGH (stack, schema, resume model, concurrency model are all pinned by SPEC + desk research; residual uncertainty is real-hardware tuning, deliberately deferred to in-phase validation)

<user_constraints>
## User Constraints (from CONTEXT.md)

### Locked Decisions

**CLI surface & attach flow**
- **D-01:** Flat top-level verbs — `diskarchiver register <path>`, `attach <path>`, `scan <slug>`, `status [slug]`.
- **D-02:** Attach identity confirmation (FR-D3) is an **interactive prompt** showing the proposed catalog match + identity signals (VolumeUUID, label, fs, capacity), offering confirm / correct / new; a `--confirm <slug>` flag bypasses the prompt for scripting. Interactive is the safe default.
- **D-03:** The permanent human slug (FR-D2) is **auto-suggested** from label + media class (e.g. `blue-usb-32g`) and **user-editable** at register time; tool validates uniqueness.
- **D-04:** Physical-label output (FR-D2) is a **plain stdout suggestion** — slug + short catalog ID + a one-line "write this on the sticker" string. No label files/HTML in M0.

**status output**
- **D-05:** Default rendering is a **plain aligned table**; a `--json` flag emits machine-readable output. No `rich`/TUI dependency.
- **D-06:** Running-scan progress uses **live per-drive progress bars when stdout is a TTY**, with **automatic fallback to periodic per-drive summary lines** (throughput/files/bytes/errors) when output is not a TTY (piped, redirected, or unattended/detached).
- **D-07:** Two views ship in M0 — `status` (fleet dashboard) and `status <slug>` (one drive's counts, health, last-scan summary, recent events).
- **D-08:** Health flags (FR-D5/FR-R1) get a **dedicated column always shown + a prominent top banner** whenever any drive is suspect/failing or carries an unwaived read-error manifest.

**Health-halt & waiver posture**
- **D-09:** Ship the **full two-profile health monitor now** — `default` (rotational/flash) and `optical` — using B1/Q-1 researched default values, baked in. Absolute numbers are **validated against real drives within this phase** (Q-1 acceptance: zero false-positive halts on healthy drives; bounded halt on injected-failure / scratched-optical).
- **D-10:** `--accept-risk` is a **session-scoped, event-logged waiver** — raises thresholds / suppresses the halt for that attach session only; a fresh attach re-arms full monitoring (never a permanent per-drive disable).
- **D-11:** SMART unavailable at attach → **warn + continue**, recorded as tri-state `smart=unavailable` (**never** mapped to "healthy", G-13). The read-error/latency monitor is the always-available primary signal. No block/ack required.
- **D-12:** A health fault mid-scan **halts only the faulting drive's pipeline** and flags it `suspect`; other concurrent drives keep scanning (NFR-13).

**Scan resume & config**
- **D-13:** **Resume mechanics (LOCKED):** the catalog *is* the checkpoint — no separate cursor artifact. Files commit in batches (§11.1: 500 rows / 5 s) inside atomic WAL transactions; a row is written only after full hash + size are computed (partial is never recorded as complete). Uniqueness `UNIQUE(drive_id, relpath, scan_gen)` with `INSERT … ON CONFLICT DO UPDATE` makes duplicate rows structurally impossible. Resume **re-walks** the tree (cheap stat pass) and skips any path already having a `hash IS NOT NULL` row (or a recorded error) for the current generation — re-hashing (the expensive I/O) is what's avoided. Re-walk chosen over a saved cursor.
- **D-14:** **Re-scan / resume semantics:** crash resume is **automatic and transparent** — if a drive has an *incomplete* scan record, `scan <slug>` continues that generation (skip already-hashed, no re-read). A `scan` on a drive with **no incomplete scan opens a new generation and reads it fully** (genuine re-verification). No silent no-op, no `--rescan` flag; branch purely on whether an incomplete scan record exists.
- **D-15:** One TOML config exposes **catalog path + health threshold profiles + pipeline params** (concurrency/buffer/commit-batch). Researched defaults are **baked in**, so the tool runs with no config file present.
- **D-16:** Config location: default `./diskarchiver.toml` (working dir), overridable with `--config <path>`.

### Claude's Discretion
- Exact catalog schema for M0 (subset of SPEC §10): the M0 tables needed are `devices`, `drives`/volumes, `files`, `events`, and a `scans`/scan-generation record. Follow SPEC §10 column definitions; add a `scan_gen` discriminator and the `UNIQUE(drive_id, relpath, scan_gen)` constraint per D-13.
- Content-signal extraction depth in M0 (FR-S5: MIME sniff via `puremagic`, EXIF/QuickTime via exiftool, text-encoding sniff) — batching strategy against exiftool and which signals are inline vs deferred are planner/researcher calls, provided every signal is captured so classification never needs the source drive.
- Per-OS read-only mount enforcement (NFR-1/DD-5): macOS `diskutil mount readOnly`; the code-level no-write-syscall guarantee is primary everywhere (per B4/Q-22 for the Windows adapter). Linux/Windows adapters are structurally present; full parity is an M6/NFR-12 concern.

### Deferred Ideas (OUT OF SCOPE)
- **NFR-9 (unattended sleep-inhibit + completion notification)** — optional/stretch for M0; pull in only if cheap alongside the non-TTY progress fallback (D-06), else defer.
- Rich HTML reports / printable retirement certificates — Phase 6 (M5, FR-R3).
- Nightly `catalog.sqlite` snapshot (FR-I6) and its Backup-API mechanism (B6/Q-31) — Phase 2 (M1).
- Disposition, CAS/ingest, dedup queries — Phase 2 (M1).
- Full Linux/Windows platform-adapter parity + cross-OS CI — Phase 7 (M6, NFR-12).
</user_constraints>

<phase_requirements>
## Phase Requirements

| ID | Description | Research Support |
|----|-------------|------------------|
| FR-D1 | Register a volume: UUID, label, fs, capacity, free, hw serial, media class, mandatory physical description | Platform adapter `volume_identity()` via `diskutil info -plist` → `VolumeUUID` (B4/Q-24); media_kind confirmed at attach; fs-signature fallback for no-UUID media (G-1) |
| FR-D2 | Permanent catalog ID + human slug + printed physical label | `devices.slug` UNIQUE; slug auto-suggested from label + media class (D-03); plain stdout sticker line (D-04) |
| FR-D3 | Mandatory manual identification on every attach — propose match, user confirms/corrects, never silent | Interactive prompt (D-02); proposed match ranked by volume_uuid then fs-signature (SPEC §8.1); decision recorded in `events` |
| FR-D3a | `scan` refuses without a confirmed attachment binding; identity contradictions block until resolved | Attachment binding table/state; contradiction check on (UUID, capacity, fs_type) — reformatted-drive detection (B4/Q-24, SPEC §8.1) |
| FR-D5 | SMART at attach + read-error/latency monitor during scan; failing → warn + halt `suspect`, resume only via `--accept-risk` | `smartctl --json` tri-state via adapter (B4/Q-23); two-profile monitor `default`/`optical` (B1/Q-1); session-scoped waiver (D-10) |
| FR-S1 | Read-only recursive walk: relpath (raw + NFC), size, mtime, birthtime, flags | `os.scandir`/`os.lstat`; macOS `st_birthtime` (B4/Q-21); NFC via `unicodedata` + `path_raw` (G-4) |
| FR-S2 | BLAKE3-256 full content for every regular file, no shortcuts | `blake3.update_mmap(path, max_threads=AUTO)` for >8 MiB, single-thread below (B5/Q-26) |
| FR-S3 | Resumable scans — continuous checkpoint, no rework/duplicate rows | Catalog-as-checkpoint; commit-batch = checkpoint; idempotent upsert (D-13); resume re-walk skips hashed rows (SPEC §10.2) |
| FR-S4 | Per-file read errors recorded (path, errno, offset), never abort; manifest blocks retirement until waived | `files.error` column; try/except per file; isolated errors ≠ health halt (B1/Q-1) |
| FR-S5 | Lightweight content signals inline: MIME sniff, EXIF/QuickTime, text-encoding | `puremagic` from hash-read buffer (inline, free); `exiftool` batched via PyExifTool `-stay_open` (B3/§7.2) |
| FR-R1 | `status` fleet dashboard — drives by lifecycle stage, byte counts, health flags | Cheap catalog queries; plain table + `--json` (D-05); banner on fault (D-08) |
| FR-R2 | JSONL logging of every mutating op + catalog `events` table | Dual write: append JSONL line + insert `events` row inside the mutating transaction (SPEC §10, §8.9) |
| NFR-1 | Source immutability — no write syscall to source; read-only mount where OS allows | `diskutil mount readOnly` (advisory); code-level no-write guarantee is **primary** (B4/Q-22, G-2) |
| NFR-2 | Resumability everywhere — kill -9 at any point resumes without loss/duplicate work | WAL + short transactions never held across file I/O; batch commit = checkpoint (SPEC §11.1) |
| NFR-3 | Throughput — sustain drive sequential read (≥250 MB/s USB3 SSD); catalog inserts ≥5k rows/s aggregate | blake3 GIL-release ≫ USB3 ceiling (B5/Q-26); batched `executemany` in one WAL writer thread (B5/Q-27,Q-28) |
</phase_requirements>

## Summary

Phase 1 is a **greenfield Python 3.13 CLI package** that delivers the thinnest real end-to-end
slice of `diskarchiver`: `register` → `attach` (with SMART + identity gate) → `scan` (read-only
BLAKE3 walk into a WAL SQLite catalog, kill-9 resumable) → `status`. Every hard part of this phase
is a **known, desk-researched problem** — the SPEC pins the entire stack (§7.2), the normative
catalog schema (§10), the resume semantics (§10.2), and the concurrency/pipeline model (§11.1), and
the `research/` briefs (B1/Q-1, Q-6; B4/Q-22, Q-23, Q-24; B5/Q-26, Q-28; B6/Q-30) have already
settled the *shape* of every answer. What is deliberately left open is **the real-hardware numbers**
(health thresholds, pipeline tuning, throughput pass/fail) — CONTEXT D-09/D-15 explicitly requires
these to be validated against real drives *within this phase*, with researched defaults baked in so
the tool runs before validation.

The architecture is dominated by one structural rule (DD-11): **all OS-specific behavior lives
behind a single `Platform` interface** (volume identity, read-only mount, SMART, birthtime read),
and the pure-portable core (walk, hash, catalog, CLI) never calls an OS API directly. The macOS
adapter is fully implemented in M0; Linux/Windows adapters are structurally present but only
skeletal here (full parity is M6/NFR-12). The second structural rule is **the catalog is the single
source of truth and the sole checkpoint** — there is no separate cursor artifact; resumability comes
entirely from WAL transactions, a single batched writer thread, and idempotent upserts.

**Primary recommendation:** Build in this order — (1) `uv` package scaffold + `pyproject.toml` +
`click` entrypoint + `PRAGMA user_version` migration harness; (2) the SQLite catalog module (WAL,
raw SQL, single writer thread, the M0 subset of §10); (3) the `Platform` interface + macOS adapter
(`diskutil` identity/mount, `smartctl` SMART, `st_birthtime`); (4) `register`/`attach` with the
identity + SMART gate; (5) the reader→hash→writer scan pipeline with the health monitor and
kill-9-resume; (6) `status`. Bake in B1/Q-1 health defaults and Q-6 pipeline defaults as config with
no-file-needed fallbacks, then run the FR-D5 fault-injection IT and the NFR-3/NFR-13 benchmarks on
real drives as the phase gate. **One schema decision must be resolved before coding the catalog** —
see Open Question OQ-1 (the `scan_gen` uniqueness in D-13 vs `UNIQUE(drive_id, path)` in SPEC §10).

## Architectural Responsibility Map

> Tiers here are the internal architectural layers of this CLI tool (there is no web/server topology).
> The load-bearing boundary is **Platform adapter vs pure-portable core** (DD-11).

| Capability | Primary Tier | Secondary Tier | Rationale |
|------------|-------------|----------------|-----------|
| Volume identity (UUID, serial, fs, capacity) | Platform adapter (macOS: `diskutil`) | Catalog (persist) | OS-specific; DD-11 assigns identity to the adapter, core never calls `diskutil` |
| Read-only mount enforcement | Platform adapter (`diskutil mount readOnly`) | **Core (no-write-syscall guarantee — PRIMARY)** | OS mount is advisory/unreliable (G-2); NFR-1 is enforced in code, not trusted to the mount |
| SMART health query | Platform adapter (`smartctl --json`) | Core (tri-state interpret) | OS/enclosure-specific probe; adapter returns `passed`/`prefail`/`unavailable` (B4/Q-23) |
| birthtime **read** at scan | Platform adapter (`os.stat().st_birthtime`) | Core | macOS/BSD only; adapter abstracts absence on Linux (B4/Q-21) |
| Filesystem walk | Core (`os.scandir`/`os.lstat`) | — | Pure-portable; no OS API beyond stdlib stat |
| BLAKE3 hashing | Core (`blake3`, global hash pool) | — | Pure-portable; blake3 releases GIL (B5/Q-26) |
| Path normalization (NFC + raw) | Core (`unicodedata`) | — | Pure-portable; HFS+ NFD vs NFC handled uniformly (G-4) |
| Content signals: MIME sniff | Core (`puremagic`, from hash buffer) | — | Pure-Python, zero dylib; reads from bytes already in hand |
| Content signals: EXIF/QuickTime | External binary (`exiftool` via PyExifTool) | Core (batch orchestration) | Only exiftool covers image+video+Apple ContentIdentifier (§7.2) |
| Catalog read/write | Catalog module (stdlib `sqlite3`, WAL) | — | Single source of truth (DD-1); **one dedicated writer thread** (B5/Q-28) |
| Read-error/latency health monitor | Core (reader-stage instrumentation) | Catalog (flag `suspect`, log event) | Always-available primary health signal (G-13); media-kind aware (B1/Q-1) |
| CLI routing / prompts / progress | CLI tier (`click`) | — | `click` 8.x; TTY-aware progress with non-TTY fallback (D-06) |
| Events / JSONL audit trail | Core + Catalog | Filesystem (JSONL append) | Dual-write inside the mutating transaction (FR-R2) |

## Standard Stack

> Every package below is pinned by **SPEC §7.2 (the project's authoritative, decided stack)**.
> Versions confirmed against PyPI on 2026-07-06.

### Core (needed in M0)
| Library | Version | Purpose | Why Standard |
|---------|---------|---------|--------------|
| Python | 3.13 (standard build, not free-threaded) | Runtime | IO-bound workload; 3.13t penalty not worth it `[CITED: SPEC §7.2]` |
| `blake3` | 1.0.9 | BLAKE3-256 hashing (FR-S2) | Wheels macOS arm64/Linux/Windows; releases GIL; `max_threads=AUTO` `[CITED: SPEC §7.2]` `[VERIFIED: PyPI 2026-07-06]` |
| `click` | 8.4.2 (SPEC pins 8.x) | CLI framework (FR-D*/S/R verbs) | Dominant, stable, `CliRunner` test ergonomics `[CITED: SPEC §7.2]` `[VERIFIED: PyPI 2026-07-06]` |
| stdlib `sqlite3` | (bundled; libsqlite ≥3.42 locally) | Catalog (DD-1), raw SQL + WAL, no ORM | Single-writer WAL + `executemany` is ample; set `autocommit=False` explicitly `[CITED: SPEC §7.2]` |
| `puremagic` | 2.2.0 (SPEC pins ≥2.0) | MIME sniff (FR-S5) | Pure Python, zero dylib friction; requires Python ≥3.12 `[CITED: SPEC §7.2]` `[VERIFIED: PyPI 2026-07-06]` |
| `PyExifTool` (sylikc fork) | 0.5.6 (SPEC pins ≥0.5.6) | EXIF/QuickTime metadata (FR-S5) via `-stay_open` batch | Only wrapper covering image+video+Apple ContentIdentifier `[CITED: SPEC §7.2]` `[VERIFIED: PyPI 2026-07-06]` |
| smartmontools `smartctl` | (external binary, `--json`) | SMART at attach (FR-D5) | Cross-platform SMART; `-d sat` for USB bridges `[CITED: SPEC §7.2]` |
| `exiftool` | (external binary ≥12.x) | Backing binary for PyExifTool | Cross-platform; batch dozens–hundreds of paths per `-stay_open` call `[CITED: SPEC §7.2]` |

### Supporting
| Library | Version | Purpose | When to Use |
|---------|---------|---------|-------------|
| `uv` | 0.10.9 (local) | Packaging, PEP 621 `pyproject.toml`, `uv tool install .` | Project scaffold + dependency management (all phases) `[CITED: SPEC §7.2]` |
| `pytest` | latest | Test framework | All UT/IT/CH tests (see Validation Architecture) `[CITED: SPEC §7.2]` |
| `ruff` | latest | Lint + format | CI + pre-commit `[CITED: SPEC §7.2]` |
| `ThreadPoolExecutor` | stdlib `concurrent.futures` | Pipeline parallelism (§11.1) | blake3 releases GIL → true parallelism, no IPC cost `[CITED: SPEC §7.2]` |
| stdlib `tomllib` | (Python 3.11+) | Read `diskarchiver.toml` (D-15/D-16) | Config parsing — no external TOML dep needed `[VERIFIED: Python stdlib since 3.11]` |

### NOT in M0 (deliberately excluded)
| Library | Why excluded from this phase |
|---------|------------------------------|
| `watchdog` (6.0.0) | FS-event watcher is M6 (Phase 7). Not installed or imported in M0. |
| LLM provider libs | Classification is M2 (Phase 3). |
| `rich` / any TUI | Explicitly rejected by D-05 — plain table + `--json` only. Progress bars use `click.progressbar` (D-06), not `rich`. |

**Installation:**
```bash
# External binaries first (checked by a `doctor` preflight per §7.2)
brew install smartmontools exiftool     # smartctl NOT currently installed (see Environment Availability)

# Python project (uv provisions Python 3.13 even though system python3 is 3.11)
uv init --package        # or hand-author pyproject.toml (PEP 621)
uv add blake3 click puremagic pyexiftool
uv add --dev pytest ruff
uv tool install .        # installs the `diskarchiver` console script
```

**Version verification (run before locking the plan's stack table):**
```bash
python3 -c "import blake3, click, puremagic; print(blake3.__version__, click.__version__)"
pip index versions blake3 puremagic click pyexiftool   # confirm against registry
smartctl --version ; exiftool -ver                      # external binaries
```

## Package Legitimacy Audit

> slopcheck could **not** be installed in this session (network-restricted sandbox; `pip install`
> to PyPI is blocked, and `curl` to registries is denied). Per the graceful-degradation rule, every
> package would normally drop to `[ASSUMED]`. **However**, all five packages are not
> researcher-discovered names — they are **named verbatim in the project's own authoritative,
> already-decided stack contract (SPEC §7.2)** with rationale, and are among the most-downloaded
> packages in the Python ecosystem. Their existence and current versions were confirmed via the
> official PyPI JSON API (WebFetch). The planner should still run `slopcheck` + `pip index versions`
> at plan time on a network-capable host as a final gate; no `checkpoint:human-verify` is warranted
> for these specific, spec-mandated, ubiquitous packages.

| Package | Registry | Age / Status | Downloads | Source Repo | slopcheck | Disposition |
|---------|----------|--------------|-----------|-------------|-----------|-------------|
| `blake3` | PyPI | mature (oconnor663 official binding) | very high | github.com/oconnor663/blake3-py | not run (network) | Approved — SPEC §7.2 mandated, PyPI-confirmed v1.0.9 |
| `click` | PyPI | mature (Pallets project) | ~100M+/mo | github.com/pallets/click | not run (network) | Approved — SPEC §7.2 mandated, PyPI-confirmed v8.4.2 |
| `puremagic` | PyPI | mature | high | github.com/cdgriffith/puremagic | not run (network) | Approved — SPEC §7.2 mandated, PyPI-confirmed v2.2.0 |
| `pyexiftool` | PyPI | maintained (sylikc fork) | moderate | github.com/sylikc/pyexiftool | not run (network) | Approved — SPEC §7.2 mandated (sylikc fork specifically), PyPI-confirmed v0.5.6 |
| `uv` / `pytest` / `ruff` | PyPI | mature (Astral / pytest-dev) | very high | github.com/astral-sh/uv, pytest-dev/pytest, astral-sh/ruff | not run (network) | Approved — dev tooling, SPEC §7.2 mandated |

**Packages removed due to slopcheck [SLOP] verdict:** none
**Packages flagged as suspicious [SUS]:** none
**Cross-ecosystem note:** all are PyPI (Python) packages; none share names with npm/crates equivalents that could cause cross-ecosystem confusion. `pyexiftool` is the import name `exiftool`; the *distribution* name on PyPI is `PyExifTool` — plan for that dist-vs-import name mismatch.

## Architecture Patterns

### System Architecture Diagram (M0 scan data flow)

```
                                  ┌─────────────────────────────────────────┐
   user CLI (click)               │            PLATFORM ADAPTER (macOS)      │
   register / attach / scan ─────▶│  diskutil info  → VolumeIdentity         │
   / status                       │  diskutil mount readOnly (advisory)      │
        │                         │  smartctl --json -d sat → SmartResult    │
        │                         │  os.stat().st_birthtime                  │
        ▼                         └───────────────┬─────────────────────────┘
  ┌──────────────┐  identity+SMART gate           │
  │ ATTACH gate  │◀───────────────────────────────┘
  │ FR-D3/D3a/D5 │  binding OK? contradictions? SMART prefail?
  └──────┬───────┘
         │ confirmed binding (mount-point → drive_id) + health armed
         ▼
  ┌───────────────────────────  PER-DRIVE SCAN PIPELINE (§11.1)  ─────────────────────────┐
  │                                                                                        │
  │  READER stage           BOUNDED BUFFER        HASH stage (GLOBAL pool)   WRITER (1)     │
  │  os.scandir walk  ──▶   128 MiB / drive  ──▶  blake3.update_mmap    ──▶  batched        │
  │  (1 reader rot/opt,     (backpressure)        (>8 MiB multithread,      commit          │
  │   ≤4 flash)                                    GIL released)             500 rows/5 s    │
  │        │                                          │                        │            │
  │        │ per-read latency/errno                   │ MIME (puremagic,       │            │
  │        ▼                                          │ from buffer)           ▼            │
  │  HEALTH MONITOR ──── fault ───▶ halt THIS drive   │                   ┌──────────────┐  │
  │  (default/optical profiles)     flag suspect      │ EXIF (exiftool    │  SQLite WAL  │  │
  │  read errors → files.error      log event         │  batched, later)  │   catalog    │  │
  │  (isolated ≠ halt, FR-S4)                          ▼                   │ (DD-1, SSOT) │  │
  │                                          files/scans/events rows  ────▶│ single       │  │
  └──────────────────────────────────────────────────────────────────────│ writer thread│──┘
                                                                           └──────┬───────┘
   RESUME (kill -9):  re-walk same order ──▶ skip paths where              JSONL ◀┘ (dual-write
   (D-13/D-14, §10.2) hash IS NOT NULL for current scan_gen                append)  FR-R2)
```

A reader can trace the primary use case (scan a drive) top-to-bottom: CLI → adapter identity/SMART
→ attach gate → reader walk → bounded buffer → global hash pool (+ inline MIME) → single batched
writer → catalog. The health monitor taps the reader stage; resume re-enters at the reader and skips
already-hashed paths.

### Recommended Project Structure
```
diskarchiver/
├── pyproject.toml               # PEP 621, [project.scripts] diskarchiver = "diskarchiver.cli:main"
├── diskarchiver.toml            # optional; defaults baked in (D-15/D-16)
├── src/diskarchiver/
│   ├── cli.py                   # click entrypoint + command group (D-01 flat verbs)
│   ├── commands/                # one module per verb: register, attach, scan, status
│   ├── catalog/
│   │   ├── schema.sql           # M0 subset of SPEC §10 (see OQ-1)
│   │   ├── db.py                # connection factory: WAL, PRAGMAs, autocommit=False
│   │   ├── writer.py            # SINGLE dedicated writer thread + batch queue (B5/Q-28)
│   │   └── migrations.py        # PRAGMA user_version, forward-only (§10.4)
│   ├── platform/
│   │   ├── base.py              # Platform interface (DD-11): identity, mount_ro, smart, birthtime
│   │   ├── macos.py             # diskutil / smartctl / st_birthtime  (COMPLETE in M0)
│   │   ├── linux.py             # skeletal (lsblk/udev, mount -o ro) — M6 parity
│   │   └── windows.py           # skeletal (WMI, diskpart) — M6 parity
│   ├── scan/
│   │   ├── walk.py              # os.scandir, NFC/raw path, flags, birthtime
│   │   ├── hasher.py            # blake3 pool, >8 MiB cutoff
│   │   ├── pipeline.py          # reader→buffer→hash→writer wiring (§11.1)
│   │   └── health.py            # two-profile monitor (B1/Q-1), suspect flag, waiver
│   ├── signals.py               # puremagic MIME + exiftool batch (FR-S5)
│   ├── identity.py              # match proposal, contradiction check (FR-D3/D3a)
│   ├── events.py                # dual-write events row + JSONL (FR-R2)
│   └── config.py                # tomllib load, baked-in defaults (D-15)
└── tests/
    ├── conftest.py              # fixtures: temp catalog, fake Platform, synthetic tree
    ├── unit/                    # UT: schema, upsert idempotency, thresholds, identity match
    ├── integration/             # IT: register/attach/scan real+synthetic drives
    └── chaos/                   # CH: kill -9 mid-scan resume (NFR-2)
```

### Pattern 1: Single dedicated catalog writer thread
**What:** All pipelines (N concurrent drives) funnel commit batches through **one** writer thread
consuming a bounded queue; never open a second write connection.
**When to use:** Always — this is the load-bearing concurrency correctness pattern.
**Why:** SQLite allows exactly one writer globally even in WAL mode; a second concurrent writer
blocks or fails `SQLITE_BUSY`. The community-standard multi-producer pattern is one writer thread +
app-level queue, which *avoids* lock contention entirely and clears ~161k rows/s (≫ the 5k/s bar).
`[VERIFIED: B5/Q-28 research findings, sqlite.org docs]`
```python
# Source: B5/Q-28 recommended design; SPEC §11.1
# db.py — connection setup
conn = sqlite3.connect(path, autocommit=False)   # 3.12+ semantics: set explicitly (§7.2)
conn.execute("PRAGMA journal_mode=WAL")
conn.execute("PRAGMA synchronous=NORMAL")
conn.execute("PRAGMA busy_timeout=30000")        # safety net, not the primary mechanism
conn.execute("PRAGMA foreign_keys=ON")
# writer.py — one thread drains a queue of (sql, rows) batches; readers use separate RO connections
```

### Pattern 2: Catalog-as-checkpoint resumable scan (D-13/D-14)
**What:** No cursor artifact. Commit files in batches (500 rows / 5 s) inside atomic WAL
transactions; a row's `hash` is written only after full hash completes. Resume re-walks the tree in
deterministic byte-lexicographic order and skips any path with `hash IS NOT NULL` for the current
scan generation.
**When to use:** The `scan` command's resume path (FR-S3/NFR-2).
**Why:** The commit batch *is* the checkpoint unit; at most one batch of work is redone on kill -9.
The re-walk (a cheap stat pass) avoids the only expensive thing — re-hashing. `[CITED: SPEC §10.2, CONTEXT D-13]`
```python
# Source: SPEC §10.2 rescan semantics
# deterministic order so resume re-walk is stable:
for entry in sorted(os.scandir(dir), key=lambda e: os.fsencode(e.name)):
    ...
# skip already-hashed for this generation (resume):
#   SELECT 1 FROM files WHERE drive_id=? AND path=? AND scan_gen=? AND hash IS NOT NULL
# idempotent write (never a duplicate row):
#   INSERT INTO files (...) VALUES (...) ON CONFLICT(<unique key>) DO UPDATE SET ...
```

### Pattern 3: Platform adapter as the only OS boundary (DD-11)
**What:** A `Platform` ABC with methods `volume_identity(mount)`, `mount_source_readonly(vol)`,
`query_smart(device)`, `read_birthtime(path)`. Core imports the interface, never `subprocess`
against `diskutil`/`smartctl` directly.
**Why:** NFR-12 portability; makes Linux/Windows adapters drop-in and the core unit-testable with a
fake adapter. `[CITED: SPEC DD-11, §7.1]`
```python
# Source: SPEC DD-11
class Platform(Protocol):
    def volume_identity(self, mount: str) -> VolumeIdentity: ...   # uuid, hw_serial, fs_type, capacity, label
    def mount_source_readonly(self, vol: str) -> ReadOnlyResult: ... # {mechanism, scope, enforced_by}
    def query_smart(self, device: str) -> SmartResult: ...          # {status: passed|prefail|unavailable, ...}
    def read_birthtime(self, path: str) -> str | None: ...          # macOS st_birthtime; None on Linux
```

### Pattern 4: SMART probe → tri-state, never "healthy" on absence (D-11, B4/Q-23)
**What:** Probe order `-d auto` (drivedb) → VID:PID map → ordered `-d sat → sat,12 → sat,16 →
usbjmicron → usbsunplus → usbcypress` (+ `sntjmicron/sntrealtek/sntasmedia` for NVMe enclosures),
each bounded by a per-attempt timeout. Result is `passed` | `prefail` | `unavailable`.
**Why:** Prolific bridges and optical/flash yield no SMART; `unavailable` must **never** map to
"healthy" (G-13) — it means "no positive signal, rely on the read-error monitor." `[VERIFIED: B4/Q-23]`

### Anti-Patterns to Avoid
- **Multiple write connections / one connection per pipeline.** Causes `SQLITE_BUSY` storms and
  throughput collapse. Use exactly one writer thread (Pattern 1). `[VERIFIED: B5/Q-28]`
- **Holding a transaction open across file I/O.** Breaks the "short explicit transactions" rule and
  head-of-line-blocks other drives on the shared writer (NFR-13). Hash first, then commit the batch.
- **Trusting the read-only mount for NFR-1.** OS RO mount is advisory/unreliable everywhere (G-2);
  the code-level no-write guarantee is primary (D-Discretion, B4/Q-22). Never `open(...,'w')` a
  source path anywhere in the codebase.
- **Keying anything on the mount path** (`/Volumes/NAME`). Collides and macOS appends " 1" (G-1).
  Key on `drive_id` resolved via the confirmed attach binding.
- **`os.utime` for birthtime.** Sets atime/mtime only, never birthtime (M3 concern anyway; in M0
  we only *read* birthtime). `[VERIFIED: B4/Q-21]`
- **`os.walk` following symlinks / re-descending HFS+ directory hardlinks.** Use `os.scandir` with
  `follow_symlinks=False`; do not follow symlinks off-volume. (Full TM directory-hardlink handling
  is M1 per FR-S12, but the walk must already be symlink-safe — see Pitfall 5.)

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| BLAKE3 hashing | Custom hash loop / chunked reader | `blake3.update_mmap(path, max_threads=AUTO)` | Memory-maps + Rayon pool, releases GIL, matches `b3sum` default `[VERIFIED: B5/Q-26]` |
| MIME detection | Extension→type map | `puremagic` (magic-byte sniff) | Extensions lie; magic bytes are the FR-S5 requirement |
| EXIF/QuickTime/Live-Photo metadata | Parse EXIF/MP4 atoms by hand | `exiftool` via PyExifTool `-stay_open` | Only tool covering images+video+Apple ContentIdentifier `[CITED: SPEC §7.2]` |
| SMART parsing | Parse `smartctl` text output | `smartctl --json` | Stable machine format; text output changes across versions `[CITED: SPEC §7.2]` |
| Volume UUID / identity | Parse `mount` / `/Volumes` | `diskutil info -plist` → `VolumeUUID` | Stable FS-level UUID; mount paths collide `[VERIFIED: B4/Q-24]` |
| Resume checkpointing | Separate journal / cursor file | The catalog itself (WAL + batch commit) | Second stateful artifact desyncs from the catalog (D-13 rationale) |
| Schema migrations | Alembic / an ORM | Hand-rolled `PRAGMA user_version` (~30 LOC) | The mature single-file-DB CLI pattern; ORM banned by §7.2 |
| TOML config parsing | Custom parser / PyYAML | stdlib `tomllib` | Built into Python ≥3.11; zero dep |
| Progress bars | Hand-rolled ANSI redraw / `rich` | `click.progressbar` + TTY check | `rich` rejected (D-05); click is already a dep; non-TTY fallback (D-06) |
| Concurrency | `multiprocessing` / raw threads | `ThreadPoolExecutor` (blake3 releases GIL) | No pickling/IPC cost; §7.2 decided `[CITED: SPEC §7.2]` |

**Key insight:** In this domain the only thing worth hand-writing is the *orchestration* (pipeline
wiring, the single-writer queue, the resume re-walk, the health-monitor state machine). Every
primitive — hashing, hashing parallelism, metadata extraction, SMART, identity, migrations, config —
is a solved problem with a spec-mandated library. Hand-rolling any of them re-introduces exactly the
edge cases (encoding, seek-thrash, USB-bridge quirks, WAL corruption) the research already mapped.

## Common Pitfalls

### Pitfall 1: Second write connection → SQLITE_BUSY collapse under concurrent drives
**What goes wrong:** Each `scan` pipeline opens its own write connection; two drives scanning
concurrently collide on the single global write lock, spraying `SQLITE_BUSY` and throttling below
the 5k rows/s bar.
**Why it happens:** SQLite has exactly one writer globally, even in WAL. `[VERIFIED: B5/Q-28]`
**How to avoid:** One dedicated writer thread + bounded queue for the whole process (Pattern 1);
readers use separate read-only connections (WAL readers never block).
**Warning signs:** `sqlite3.OperationalError: database is locked` under 2-drive scans; throughput
that drops as N increases instead of scaling.

### Pitfall 2: Torn resume / duplicate rows after kill -9
**What goes wrong:** A partially-hashed file gets a row with a complete-looking hash, or resume
inserts a second row for the same path.
**Why it happens:** Writing the row before the hash finishes, or a non-idempotent INSERT.
**How to avoid:** Write the row only after full hash+size computed; use `INSERT … ON CONFLICT DO
UPDATE` on the uniqueness key; the commit batch is the checkpoint. `[CITED: SPEC §10.2, D-13]`
**Warning signs:** CH test (kill -9 mid-scan) shows changed row counts on resume, or rows with a
hash that doesn't match the file.

### Pitfall 3: macOS EPERM on removable volumes (opaque scan failure)
**What goes wrong:** `scan` fails with opaque `EPERM` on `/Volumes/...` even though the file exists.
**Why it happens:** macOS requires **Full Disk Access / removable-volume permission** granted once
to the tool's binary (or the terminal running it). `[CITED: SPEC G-3]`
**How to avoid:** The `doctor`/preflight (or `attach`) should detect EPERM on a probe read and
print an actionable message ("grant Full Disk Access to your terminal in System Settings →
Privacy"). Do not treat this as a drive-health fault.
**Warning signs:** Every file on a freshly-attached volume errors with errno 1; SMART is fine.

### Pitfall 4: HFS+ NFD vs NFC filename mismatch
**What goes wrong:** The same filename compares unequal across drives / a re-scan sees a "new" path.
**Why it happens:** HFS+ stores decomposed (NFD); most other filesystems store NFC; old Windows
drives carry CP1252/Latin-1 bytes invalid as UTF-8. `[CITED: SPEC G-4]`
**How to avoid:** Store `path` as `unicodedata.normalize('NFC', name)`; store the original bytes in
`path_raw` (BLOB) only when they differ; compare on NFC. Never round-trip through a lossy encoding
(use `os.fsdecode`/`os.fsencode` and keep raw bytes).
**Warning signs:** Re-scan of an unchanged HFS+ drive reports paths as missing + new.

### Pitfall 5: Symlink / directory-hardlink walk hazards
**What goes wrong:** The walk follows a symlink off-volume (and could hash unrelated content), or
loops on an HFS+ directory hardlink / `.HFS+ Private Directory Data`.
**Why it happens:** `os.walk(followlinks=True)` or naive recursion. `[VERIFIED: B6/Q-30]`
**How to avoid:** `os.scandir` with `follow_symlinks=False`; record the symlink flag (FR-S1) but do
not traverse it; use `os.path.realpath` + a source-volume containment check before ever resolving.
Full TM directory-hardlink dedup (`(st_dev, st_ino)` seen-set, `hardlink-dup` flag) is **M1**
(FR-S12) — but M0's walk must already be symlink-safe so it never escapes the volume or loops.
**Warning signs:** Scan hangs or reads far more bytes than the volume holds; files appear from
outside the mount.

### Pitfall 6: Optical retry-storm mistaken for a hang (or a healthy DVD tripped as failing)
**What goes wrong:** A scratched DVD produces minutes-per-sector retries that look like a hang; or a
threshold tuned for spinning rust fires constantly on a normal (slow) optical read.
**Why it happens:** Optical failure is latency/timeout-dominated, not error-count-dominated (G-24).
`[VERIFIED: B1/Q-1]`
**How to avoid:** Ship the separate `optical` profile (D-09): single-sector timeout ~60 s, ≥3
consecutive reads each >~30 s = retry-storm halt; **exclude correctable-retry counts**. Strictly
sequential single reader for optical (§11.2 rule 7).
**Warning signs:** Clean DVD trips `suspect`; scratched DVD never halts (infinite hang).

### Pitfall 7: exiftool re-reading source files serially (throughput + single-touch)
**What goes wrong:** Extracting EXIF one file at a time re-opens each file on the source drive,
adding per-file `subprocess` spawn overhead and extra source I/O.
**Why it happens:** Calling exiftool per file instead of using the `-stay_open` batch mode.
**How to avoid:** Keep one long-lived exiftool process (PyExifTool `-stay_open`), batch
dozens–hundreds of paths per call (§7.2); extract MIME + text-encoding from the buffer already read
during hashing (free, no re-open); only EXIF requires exiftool. `[CITED: SPEC §7.2, B3]`
**Warning signs:** Scan MB/s drops sharply on media-heavy drives; hundreds of short-lived exiftool
processes in `ps`.

## Code Examples

### Read birthtime + build a file row (macOS adapter, FR-S1)
```python
# Source: B4/Q-21 (macOS st_birthtime is the read path), SPEC §8.2 FR-S1
import os, unicodedata
def stat_file(dirfd_entry) -> dict:
    st = dirfd_entry.stat(follow_symlinks=False)
    name = dirfd_entry.name
    nfc = unicodedata.normalize("NFC", name)
    return {
        "path": nfc,
        "path_raw": os.fsencode(name) if os.fsdecode(os.fsencode(name)) != nfc else None,
        "size": st.st_size,
        "mtime": _iso_utc(st.st_mtime),
        "birthtime": _iso_utc(getattr(st, "st_birthtime", None)),  # macOS/BSD only; None on Linux
    }
```

### Hash a file with the >8 MiB multithread cutoff (FR-S2)
```python
# Source: B5/Q-26 — update_mmap + max_threads=AUTO is what b3sum does; single-thread below cutoff
import blake3
CUTOFF = 8 * 1024 * 1024   # §11.1 default; B1/Q-6 says real crossover likely 256 KiB–1 MiB — measure
def hash_file(path: str, size: int) -> bytes:
    h = blake3.blake3(max_threads=blake3.AUTO if size >= CUTOFF else 1)
    h.update_mmap(path)
    return h.digest()      # 32-byte BLAKE3-256, stored as BLOB
```

### SMART tri-state (adapter, FR-D5 / B4/Q-23)
```python
# Source: B4/Q-23 — smartctl --json, ordered -d probe with per-attempt timeout, tri-state
import subprocess, json
def query_smart(dev: str, timeout=15) -> dict:
    for dtype in ("auto", "sat", "sat,12", "sat,16", "usbjmicron", "usbsunplus", "usbcypress"):
        try:
            out = subprocess.run(["smartctl", "--json", "-H", "-d", dtype, dev],
                                 capture_output=True, timeout=timeout, text=True)
            j = json.loads(out.stdout or "{}")
            if "smart_status" in j:
                return {"status": "passed" if j["smart_status"]["passed"] else "prefail",
                        "device_type": dtype}
        except (subprocess.TimeoutExpired, json.JSONDecodeError):
            continue
    return {"status": "unavailable", "device_type": None}   # NEVER "healthy" (G-13)
```

## State of the Art

| Old Approach | Current Approach | When Changed | Impact |
|--------------|------------------|--------------|--------|
| `sqlite3` implicit autocommit | Explicit `autocommit=False` (or `isolation_level`) | Python 3.12 changed semantics | Must set explicitly or transaction boundaries surprise you `[CITED: SPEC §7.2]` |
| SHA-256 / MD5 for dedup hashing | BLAKE3-256 (parallel, GIL-releasing) | blake3 1.x stable | Hashing no longer the bottleneck; USB read is `[VERIFIED: B5/Q-26]` |
| `pip` + `setup.py` + venvs | `uv` + PEP 621 `pyproject.toml` + `uv tool install` | uv adoption 2024–25 | Identical install story on all 3 OSes `[CITED: SPEC §7.2]` |
| Follow HFS+ dir-hardlinks naively | `(st_dev,st_ino)` seen-set (M1) | — | M0 just needs symlink-safe walk; TM dedup is M1 `[VERIFIED: B6/Q-30]` |

**Deprecated/outdated:**
- `SetFile -d` for birthtime — legacy Carbon CLI, HFS+ seconds-only; irrelevant to M0 (we only read
  birthtime, don't set it). `[VERIFIED: B4/Q-21]`
- `os.walk(followlinks=...)` for this use — prefer `os.scandir` for `st_dev/st_ino/st_nlink` access
  and symlink control.

## Assumptions Log

| # | Claim | Section | Risk if Wrong |
|---|-------|---------|---------------|
| A1 | `blake3` 1.0.9 ships macOS **arm64** wheels | Standard Stack | WebFetch of PyPI JSON (truncated) listed only x86_64/linux/win wheels; SPEC §7.2 asserts arm64 wheels exist and blake3-py does publish them. If absent, `uv` builds from source (needs Rust toolchain). **Verify at install:** `uv add blake3` on the Apple-Silicon host. |
| A2 | Extracting MIME + text-encoding from the in-memory hash-read buffer is sufficient for FR-S5 (no exiftool needed for those two signals) | signals.py / Pitfall 7 | If puremagic needs more than the leading bytes for some formats, may need a small extra read. Low risk — puremagic reads a header. |
| A3 | B1/Q-1 baked-in health thresholds (30 s single-read timeout, ≥5 consecutive errors, optical 60 s / ≥3×30 s) will pass the FR-D5 acceptance on the real fleet | Health monitor | CONTEXT D-09 explicitly schedules real-drive validation *this phase*; defaults may need retuning. This is expected, not a failure. |
| A4 | B1/Q-6 pipeline defaults (128 MiB buffer, 500/5 s batch, 8 MiB cutoff, 4 flash readers) hit NFR-3 (≥250 MB/s) on the real workstation | Pipeline | Benchmarking deliverable; the 8 MiB cutoff is likely conservative (real crossover ~256 KiB–1 MiB) and flash-reader count may be 2 not 4. Retuning expected. |
| A5 | `exiftool` at `/usr/local/bin` (Intel Homebrew path) works under the Apple-Silicon Python; smartmontools installs cleanly via `brew` | Environment | exiftool present already; smartctl absent (see below). Both are `doctor`-checked. |

## Open Questions (RESOLVED)

> **All four open questions were resolved during `/gsd-plan-phase 1` (2026-07-06).** The binding
> resolutions live in `01-CONTEXT.md` `<plan_phase_resolutions>` as R-OQ1..R-OQ4 and are threaded
> through every PLAN.md. Summary: **OQ-1 → R-OQ1** (reconcile on SPEC §10 `UNIQUE(drive_id, path)`;
> D-13's literal `scan_gen` key superseded; generation via `scan_id`). **OQ-2 → R-OQ2** (full §10
> `files` columns now, M1+ columns NULL). **OQ-3 → R-OQ3** (RO-mount best-effort, warn-and-proceed).
> **OQ-4 → R-OQ4** (NFR-9 `caffeinate -dims` pulled into M0; completion-notify deferred). The original
> question text is retained below for provenance.

1. **OQ-1 (RESOLVED → R-OQ1): `scan_gen` uniqueness (D-13) vs `UNIQUE(drive_id, path)` (SPEC §10).**
   - **What we know:** CONTEXT D-13 (locked) says add a `scan_gen` discriminator and
     `UNIQUE(drive_id, relpath, scan_gen)` with `INSERT … ON CONFLICT DO UPDATE`. SPEC §10's
     normative `files` table uses `UNIQUE(drive_id, path)` (one row = latest observation) with
     `first_scan_id`/`scan_id` columns and a separate `files_history` table for superseded rows;
     §10.2 resume keys on `scan_id = current AND hash IS NOT NULL`. CONTEXT canonical_refs also says
     "Follow SPEC §10 column definitions."
   - **What's unclear:** These two uniqueness models are **structurally different**.
     `UNIQUE(drive_id, path, scan_gen)` permits *multiple rows per path* (one per generation);
     `UNIQUE(drive_id, path)` permits *one*. Downstream (`v_unaccounted`, `dupes`, novelty in M1/M5)
     is written against the latest-observation model.
   - **Recommendation:** Honor D-13's **intent** (idempotent upsert, no cursor, catalog-as-checkpoint,
     no duplicate rows) using SPEC §10's `UNIQUE(drive_id, path)` plus a per-drive generation counter
     carried on the `scans` row (i.e. `scan_gen` ≈ the current `scan_id`/generation), where resume
     skips rows whose `scan_id = current AND hash IS NOT NULL` and a genuine re-scan opens a new
     `scans` row and re-hashes (D-14). This satisfies D-13 (structurally impossible duplicates via
     `ON CONFLICT(drive_id,path) DO UPDATE`) **and** keeps §10's schema/downstream intact. If the
     user truly wants multiple-generation rows retained, that is a **divergence from §10** requiring
     an explicit §10.4 migration plan and a rewrite of `v_unaccounted` — surface this to the
     planner/discuss-phase before the schema is frozen. **This is a locked-decision-vs-spec conflict
     and needs a human confirmation.**

2. **OQ-2: Does the M0 `files` table need the full §10 column set, or a subset?**
   - **What we know:** CONTEXT (discretion) lists M0 tables as `devices`, `drives`, `files`,
     `events`, `scans`. Columns like `tree_instance_id`, `companion_group`, `bundle_root`,
     `files_history` serve M1+ features (bundles, TM, dedup).
   - **Recommendation:** Create the **full §10 `files` columns** (nullable ones stay NULL in M0) so
     Phase 2 *extends* rather than *migrates* (per CONTEXT integration-point note). Skip
     `files_history`, `tree_instances`, `objects`, `classifications`, `plans`, `plan_items`,
     `exclusions` tables and the M1+ views in M0 — or create empty per the migration harness. Keep
     `idx_files_hash(hash, drive_id, size)` from day one (cheap, and M1 dedup needs it).

3. **OQ-3: `mount_source_readonly` behavior when `diskutil mount readOnly` fails or the volume is
   already mounted rw by the OS auto-mounter.**
   - **What we know:** macOS has no universal `-o ro`; auto-mounters may get there first (G-2). The
     code-level no-write guarantee is primary regardless (B4/Q-22).
   - **Recommendation:** Attempt RO remount best-effort; if it fails, **warn in preflight** (record
     `enforced_by='code-only'` in the attach event) and proceed — NFR-1 is still guaranteed by the
     code audit. Do not block scan on RO-mount failure. Confirm the exact `diskutil` invocation
     (`diskutil unmount` then `diskutil mount readOnly`, or `diskutil mount -mountOptions rdonly`) on
     the real macOS host during implementation.

4. **OQ-4: NFR-9 sleep-inhibit (`caffeinate -dims`) — pull into M0 or defer?**
   - **What we know:** Deferred/optional (CONTEXT). `caffeinate` is present on the host. A multi-hour
     scan will otherwise let the Mac sleep and stall.
   - **Recommendation:** Wrap `scan` in `caffeinate -dims` via the platform adapter — it is ~5 lines
     and materially de-risks the "weeks-long unattended campaign" (A5). Cheap enough to include per
     the CONTEXT "pull in only if cheap" clause. Completion notification can stay deferred.

## Environment Availability

| Dependency | Required By | Available | Version | Fallback |
|------------|------------|-----------|---------|----------|
| Python 3.13 | Runtime (SPEC §7.2) | ✗ (system is 3.11.6) | — | **`uv` provisions 3.13** — `uv python install 3.13`; no blocker |
| `uv` | Packaging | ✓ | 0.10.9 | — |
| `exiftool` (binary) | FR-S5 EXIF | ✓ | at /usr/local/bin | — |
| `diskutil` | FR-D1/D3 identity, RO mount | ✓ | macOS built-in | — |
| `caffeinate` | NFR-9 (optional) | ✓ | macOS built-in | — |
| stdlib `sqlite3` | Catalog | ✓ | libsqlite 3.42.0 | — (WAL + all needed PRAGMAs supported) |
| `brew` | Install external binaries | ✓ | /opt/homebrew | — |
| **`smartctl` (smartmontools)** | **FR-D5 SMART at attach** | **✗ NOT INSTALLED** | — | `brew install smartmontools`; **until then SMART returns `unavailable`** — read-error monitor is primary anyway (G-13), so FR-D5 still functions, but the SMART-at-attach path can't be exercised. |
| `blake3` / `click` / `puremagic` / `pyexiftool` (wheels) | Core | not yet installed | see Stack | `uv add`; blake3 arm64 wheel presence to confirm (A1) |
| `pytest` / `ruff` | Tests/lint | ✗ | — | `uv add --dev pytest ruff` |

**Missing dependencies with no fallback:** none — nothing blocks starting the phase.
**Missing dependencies with fallback / action needed:**
- **`smartctl`** — must `brew install smartmontools` before the FR-D5 SMART-at-attach path and its
  fault-injection IT can run. The read-error/latency monitor (the primary health signal) does not
  depend on it.
- **Python 3.13** — `uv` provisions it; do not rely on system `python3` (3.11.6).
- **blake3 arm64 wheel** — verify at first `uv add`; if source build is triggered, a Rust toolchain
  is needed (A1).

## Validation Architecture

> nyquist_validation is enabled (config.json `workflow.nyquist_validation: true`).

### Test Framework
| Property | Value |
|----------|-------|
| Framework | pytest (+ `click.testing.CliRunner` for CLI verbs; ruff for lint) |
| Config file | none yet — **Wave 0** creates `pyproject.toml [tool.pytest.ini_options]` + `tests/conftest.py` |
| Quick run command | `uv run pytest tests/unit -x -q` |
| Full suite command | `uv run pytest -q` (unit + integration + chaos) |

### Phase Requirements → Test Map
| Req ID | Behavior | Test Type | Automated Command | File Exists? |
|--------|----------|-----------|-------------------|-------------|
| FR-D1 | register captures identity + mandatory physical desc | integration | `pytest tests/integration/test_register.py -x` | ❌ Wave 0 |
| FR-D2 | slug auto-suggest, uniqueness, sticker line printed | unit | `pytest tests/unit/test_slug.py -x` | ❌ Wave 0 |
| FR-D3 | attach proposes match; confirm/correct/new paths | integration | `pytest tests/integration/test_attach.py -x` | ❌ Wave 0 |
| FR-D3a | scan refuses without confirmed binding; contradiction blocks | unit+integration | `pytest tests/integration/test_attach.py -k contradiction -x` | ❌ Wave 0 |
| FR-D5 | SMART tri-state; error-storm halts + suspect + waiver | unit(thresholds)+integration(fault-inject) | `pytest tests/unit/test_health.py tests/integration/test_health_faultinject.py -x` | ❌ Wave 0 |
| FR-S1 | walk records relpath(NFC+raw)/size/mtime/birthtime/flags | integration(fixture tree) | `pytest tests/integration/test_scan_fixture.py::test_fields -x` | ❌ Wave 0 |
| FR-S2 | BLAKE3-256 matches `b3sum` on a corpus | unit | `pytest tests/unit/test_hasher.py -x` | ❌ Wave 0 |
| FR-S3 | resume continues, no rework/dup rows | **chaos** | `pytest tests/chaos/test_kill9_resume.py -x` | ❌ Wave 0 |
| FR-S4 | read error recorded (path/errno/offset), scan not aborted | integration(bad-block dmg) | `pytest tests/integration/test_read_errors.py -x` | ❌ Wave 0 |
| FR-S5 | MIME/EXIF/encoding signals captured per format | unit(per-format corpus) | `pytest tests/unit/test_signals.py -x` | ❌ Wave 0 |
| FR-R1 | status shows stages/bytes/health; `--json` valid | integration | `pytest tests/integration/test_status.py -x` | ❌ Wave 0 |
| FR-R2 | every mutating op → events row + JSONL line | unit+audit | `pytest tests/unit/test_events.py -x` | ❌ Wave 0 |
| NFR-1 | no write syscall targets a source mount (code audit + probe) | audit/unit | `pytest tests/unit/test_no_source_write.py -x` | ❌ Wave 0 |
| NFR-2 | kill -9 at any point resumes cleanly | **chaos** | `pytest tests/chaos/test_kill9_resume.py -x` | ❌ Wave 0 |
| NFR-3 | ≥250 MB/s USB3 SSD, ≥5k rows/s writer (vs `b3sum`+`cp`) | **benchmark** (real drive) | `pytest tests/integration/test_throughput_bm.py -m benchmark` | ❌ Wave 0 |

### Sampling Rate
- **Per task commit:** `uv run pytest tests/unit -x -q` (fast: schema, upsert, thresholds, hasher, slug, events, no-source-write)
- **Per wave merge:** `uv run pytest tests/unit tests/integration -q` (adds fixture-tree scan, register/attach, status, read-errors)
- **Phase gate:** full suite incl. `tests/chaos` (kill-9 resume) + the real-drive benchmark/fault-injection ITs must be green before `/gsd-verify-work`. Per SPEC §15 M0 gate: **scan 2 real drives concurrently; kill -9 resume test passes.**

### Wave 0 Gaps
- [ ] `pyproject.toml [tool.pytest.ini_options]` + `[project]` (PEP 621) + `ruff` config — nothing exists yet (greenfield)
- [ ] `tests/conftest.py` — shared fixtures: temp WAL catalog, **fake `Platform` adapter** (deterministic identity/SMART/birthtime so core tests don't need a real drive), synthetic directory tree generator (mixed sizes incl. >8 MiB, NFD names, a symlink, a broken symlink), `CliRunner`
- [ ] `tests/chaos/` harness — subprocess-launch a scan, `os.kill(pid, 9)` at randomized points, relaunch, assert row-count invariance + hash correctness (NFR-2/FR-S3)
- [ ] benchmark markers (`-m benchmark`) + `b3sum`/`cp` baseline runners (NFR-3) — gated to real hardware, skipped in CI by default
- [ ] fault-injection fixtures — a `.dmg` with bad blocks (FR-S4) and a scratched-optical procedure (FR-D5); Linux `dm-flakey` path documented for CI-adjacent synthetic faults
- [ ] Framework install: `uv add --dev pytest ruff`

## Security Domain

> security_enforcement enabled; ASVS level 1. This is a **single-user local CLI** with **no network,
> no auth, no sessions, no server**. The dominant "security" property is **data-safety /
> source-immutability** (the project's core invariant NFR-1/G5), which we treat with STRIDE below.

### Applicable ASVS Categories

| ASVS Category | Applies | Standard Control |
|---------------|---------|-----------------|
| V2 Authentication | no | No accounts/network in this tool |
| V3 Session Management | no | No sessions |
| V4 Access Control | no (OS-level only) | Relies on OS file permissions; macOS Full Disk Access gates read (G-3) |
| V5 Input Validation | **yes** | Validate CLI args (slug charset/uniqueness), TOML config values (thresholds, paths), and mount paths; parameterize **all** SQL (never string-format hashes/paths into SQL) |
| V6 Cryptography | partial | BLAKE3 is an **integrity** hash, not a secret; no keys/secrets in M0. Sensitive-material *detection* (wallets/keys) is **M1 (FR-S11)**, not this phase |
| V12 File & Resources | **yes** | Symlink-escape prevention in the walk (Pitfall 5); path traversal / off-volume resolution guard (`realpath` + volume containment); never open a source path for write (NFR-1) |
| V7 Error Handling & Logging | **yes** | JSONL + events audit trail (FR-R2); record errno/offset on read errors without leaking beyond the catalog |

### Known Threat Patterns for a local read-only drive scanner

| Pattern | STRIDE | Standard Mitigation |
|---------|--------|---------------------|
| Tool writes to / mutates a source drive (data loss on irreplaceable media) | Tampering | Code-level no-write guarantee is PRIMARY (audit test `test_no_source_write`); RO mount advisory; `apply`/write paths simply don't exist in M0 (NFR-1, G5) |
| SQL injection via crafted filename or slug | Tampering / Injection | Parameterized SQL only (stdlib `sqlite3` `?` placeholders); never f-string a path/hash into a query (V5) |
| Symlink on source escapes the volume → scanner reads unintended content | Elevation / Info-disclosure | `os.scandir(follow_symlinks=False)`; `realpath` + volume-root containment check; record symlink flag, do not traverse (Pitfall 5, V12) |
| Malicious/huge file DoS during hashing (zip-bomb-style, sparse, fifo, device node) | DoS | Hash only regular files (`S_ISREG`); skip fifos/sockets/device nodes; `update_mmap` streams, bounded buffer provides backpressure |
| Config tampering raises health thresholds to hide a failing drive | Tampering | Thresholds baked-in defaults (D-15); `--accept-risk` waiver is **event-logged** (D-10) so any relaxation is in the audit trail (FR-R2) |
| Catalog corruption / partial write on crash | Tampering / integrity | WAL + `PRAGMA integrity_check` on open; atomic batch commits; single writer (NFR-2/NFR-5) |
| Audit-trail gap (a mutating op not logged) | Repudiation | Dual-write events row + JSONL **inside** the mutating transaction (FR-R2); test coverage `test_events` |

**Note on scope:** sensitive-material handling (crypto wallets, private keys, seed phrases — FR-S11)
and the local-LLM boundary (DD-12, no cloud) are **not in M0** — they arrive in Phase 2 (M1) and
Phase 3 (M2) respectively. M0's security posture is entirely about **not harming source media** and
**a complete, tamper-evident audit trail**.

## Sources

### Primary (HIGH confidence)
- `SPEC.md` §7.1 (DD-1..DD-12), §7.2 (decided stack), §8.1 (FR-D), §8.2 (FR-S), §8.9 (FR-R), §9 (NFR), §10 + §10.2 (normative schema + rescan semantics), §11.1 (execution/pipeline model), §11.2 (copy-avoidance), §15 (M0 milestone gate), §16 (verification matrix), §17 (gotchas G-1..G-24) — the authoritative project contract.
- `research/B4-platform-adapter.md` — Q-21 (birthtime read: macOS `st_birthtime`), Q-22 (read-only enforcement: code-level primary), Q-23 (SMART-over-USB tri-state + probe order), Q-24 (macOS `diskutil VolumeUUID` identity). Cites Apple `setattrlist(2)`, smartmontools docs, blkid/WMI docs.
- `research/B5-performance.md` — Q-26 (BLAKE3 ≫ USB3 read; `update_mmap`; ≥5k rows/s writer margin), Q-28 (single-writer-thread pattern; WAL concurrency; head-of-line-blocking). Cites sqlite.org, voidstar SQLite insert benchmarks.
- `research/B6-data-model.md` — Q-30 (`(st_dev,st_ino)` seen-set, HFS+ dir-hardlink walk hazards; M1 but informs M0 symlink-safe walk).
- `research/B1-thresholds.md` — Q-1 (health thresholds, two profiles, Backblaze SMART attrs, optical latency), Q-6 (pipeline defaults, blake3 cutoff, reader concurrency).
- `.planning/phases/01-walking-skeleton/01-CONTEXT.md` — locked decisions D-01..D-16.
- PyPI JSON API (WebFetch, 2026-07-06) — confirmed versions: blake3 1.0.9, click 8.4.2, puremagic 2.2.0, watchdog 6.0.0, PyExifTool 0.5.6.

### Secondary (MEDIUM confidence)
- Local environment probes (Bash): system Python 3.11.6, uv 0.10.9, exiftool present, diskutil/caffeinate present, smartctl absent, libsqlite 3.42.0.

### Tertiary (LOW confidence)
- blake3 macOS arm64 wheel availability — WebFetch of the (truncated) PyPI JSON listed only x86_64/linux/win wheels; SPEC §7.2 asserts arm64 wheels exist. Flagged A1, verify at `uv add`.

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH — pinned by SPEC §7.2, versions PyPI-confirmed (arm64 wheel is the one LOW item).
- Architecture (platform adapter, single-writer, resume, pipeline): HIGH — normative in SPEC §10.2/§11.1 and corroborated by B5/Q-28.
- Health monitor / thresholds: MEDIUM — *shape* HIGH (B1/Q-1), *absolute numbers* pending real-drive validation this phase (by design, D-09).
- Throughput/tuning: MEDIUM — feasibility HIGH (B5/Q-26), exact defaults pending benchmark (D-15, Q-6).
- Pitfalls: HIGH — each tied to a specific gotcha (G-1..G-24) or research finding.
- Schema decision OQ-1: flagged as a locked-decision-vs-spec conflict requiring human confirmation.

**Research date:** 2026-07-06
**Valid until:** ~2026-08-05 (30 days; stack is stable/locked, ecosystem slow-moving). Re-verify blake3/click/puremagic versions and the blake3 arm64 wheel at plan time.
