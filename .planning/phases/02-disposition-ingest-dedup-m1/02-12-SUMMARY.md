---
phase: 02-disposition-ingest-dedup-m1
plan: 12
subsystem: capture
tags: [capture, fused-pass, cas, single-read, disposition, lifecycle, fr-d4, fr-r4, fr-s9, fr-i5]

# Dependency graph
requires:
  - phase: 02-04
    provides: keep-dominance disposition composition + junk file-level skip
  - phase: 02-05
    provides: bundle/container detection (is_container, BundleConfig)
  - phase: 02-06
    provides: sensitive detector + apply_force_keep (D2-04 rescue)
  - phase: 02-07
    provides: Time Machine detector + is_protected_tree_member
  - phase: 02-08
    provides: preflight-dest verdict + latest_preflight_verdict gate helper
  - phase: 02-09
    provides: cas.store finalize_published_temp / TeePool (destination CAS publish)
provides:
  - "scan.capture.capture_drive — fused single-read scan+hash+tee+disposition pipeline (sibling to scan_drive, D2-11 unchanged)"
  - "cas.store.hash_and_tee_temp — the fused single-read hash+tee-write primitive (lives in the sanctioned CAS destination-writer package, NFR-1)"
  - "commands.capture.run — capture lifecycle: FUSED/INDEX-ONLY, status advance, FR-R4 events, FR-S9 summary"
  - "config.Config.destination — the runtime destination root field (previously missing; 02-08 flagged the gap)"
affects: [02-13-ingest, retirement-proof, 02-15-real-mount]

# Tech tracking
tech-stack:
  added: []  # pure stdlib + already-pinned blake3/click + intra-repo modules; no installs
  patterns:
    - "Single-read fused pass: ONE source read feeds BLAKE3 + the header sniff + the CAS temp (§11.2.4/G2)"
    - "Broad-tee-then-reclaim: capture tees anything not matching a file-level junk skip; directory skips reclaimed post-disposition by 02-09 auto-clean (G1-safe)"
    - "D2-04 absolute rescue: a sensitive hit / TM member is teed even inside a skip-ruled file"
    - "All destination writes confined to the sanctioned cas package so the NFR-1 static open-mode audit stays clean"
    - "Committed-truth tallies (WR-02): FR-S9 files/bytes/errors/novelty derived from files rows + v_drive_novelty, never in-run counters"

key-files:
  created:
    - src/diskarchiver/scan/capture.py
    - tests/unit/test_capture_pipeline.py
    - tests/integration/test_capture_command.py
    - tests/integration/test_capture_purity_concurrency.py
  modified:
    - src/diskarchiver/commands/capture.py
    - src/diskarchiver/cas/store.py
    - src/diskarchiver/config.py
    - tests/unit/test_cli_verbs.py

key-decisions:
  - "Per-entry skip during the streaming walk = file-level junk_always ONLY (name/path determinable pre-read); directory-granularity skips (backup-tree/os/cache/empty) resolve GLOBALLY post-walk via 02-04 keep-dominance and are reclaimed by the 02-09 teed-then-skipped auto-clean — G1-safe (tee more, cleanup reclaims)"
  - "The fused hash+tee-write primitive hash_and_tee_temp lives in cas/store.py (the sanctioned destination-writer) so scan/capture.py contains NO write-mode open and the NFR-1 static audit passes"
  - "Both FUSED and INDEX-ONLY resolve disposition and reach 'classified'; NEITHER advances to 'ingested' (that is 02-13). Index-only stages zero CAS objects and prints a deferred-ingest notice (FR-I5)"
  - "Time Machine detection is wired post-walk but guarded by platform capability so a non-macOS / test platform is a clean no-op (the fake_platform lacks is_time_machine_volume)"

requirements-completed: [FR-D4, FR-R4, FR-S9]

# Metrics
duration: ~90min
completed: 2026-07-07
tasks: 3
files: 8
---

# Phase 2 Plan 12: `capture` — Fused Scan+Hash+Tee+Disposition Summary

**The campaign workhorse: `capture_drive` reads each source file exactly once and, in that
single read, hashes + catalogs + tees keep-candidates to the destination CAS (§11.2.4/G2),
publishing each teed temp via the 02-09 `finalize_published_temp` protocol (no second source
read-open, never-stage-known); the `capture` command advances `drives.status`
registered→scanned→classified with an FR-R4 event per transition, prints the FR-S9
committed-truth per-scan summary, and degrades to index-only (no CAS) when the
destination/preflight is unavailable — all while `scan` stays byte-for-byte unchanged (D2-11).**

## What was built

**`scan/capture.py` — `capture_drive` (391 lines).** A NEW sibling to `scan_drive` reusing its
walk skeleton, `hash_fn` injection seam, walk-time-error rows, OSError durable-error path, and
health-monitor halt-this-drive-only behavior. In FUSED mode the keep path performs ONE fused
read (`cas.store.hash_and_tee_temp`) yielding the BLAKE3 digest, the header sniff bytes (for
MIME/kind/EXIF + sensitive detection — no second open), and a CAS temp; the temp is published
inline via `cas_store.finalize_published_temp` (fsync + re-hash-from-destination + atomic
rename), and `objects.state` goes pending→staged strictly after publish. Every row funnels
through the ONE `CatalogWriter`; the objects row is inserted on first sight and upgraded to
`sensitive=1` on a hit. Directory skips are left to the post-walk keep-dominance composition;
file-level `junk_always` matches are hashed+catalogued but NOT teed (never-stage-skipped), and
a sensitive-hit or Time Machine member is force-teed even inside a skip-ruled file (D2-04
rescue). INDEX-ONLY mode (no destination) hashes + catalogs + sniffs with no CAS write (FR-I5).

**`cas/store.py` — `hash_and_tee_temp`.** The fused single-read hash+tee-write primitive, added
to the sanctioned CAS destination-writer package: it opens the source read-only exactly once,
streams the bytes into BLAKE3 AND a `.tmp-capture-*` file under `staging_root/objects`, and
returns `(digest, header, tmp_path)`. Its digest is byte-identical to `hasher.hash_file`, so the
`finalize_published_temp` re-hash-from-destination verify passes.

**`commands/capture.py` — `run(config_path, slug)`.** Mirrors the `scan` command lifecycle: drive
binding resolution (FR-D3a), SMART/`--accept-risk` gate, catalog-as-checkpoint resume, single
`CatalogWriter` under the inhibit-sleep guard, and a fail-resumable handler that marks the
generation `interrupted` + emits `capture-interrupted` + raises a clean `ClickException`
(never a stranded `running` nor a raw sqlite traceback). It picks FUSED vs INDEX-ONLY from
`config.destination` reachability + a persisted `preflight-dest` pass verdict (FR-I8), wires the
post-walk Time Machine detector (guarded) + 02-04 keep-dominance composition, advances
`drives.status` registered→scanned→classified with `capture-open`/`capture`/`capture-classified`
events (FR-D4/FR-R4), and prints the FR-S9 summary (files, bytes, errors, novelty % from
`v_drive_novelty`, throughput MiB/s, staged-keep count) — all from committed truth (WR-02).

**`config.Config.destination`.** Added the missing runtime destination field (02-08's noted gap),
read from the TOML top-level `destination` key.

## G1-critical invariants upheld

- **Single source read-open per keep file** — the fused read produces digest + header + temp;
  the publish re-opens only the destination temp. Proven by a spy that asserts exactly one read
  per teed file and zero plain-hash calls for it.
- **No source write ever (NFR-1/DD-5)** — `scan/capture.py` contains no write-mode `open`; all
  destination writes are confined to the `cas` package. The static open-mode audit and a
  source-immutability runtime probe both pass.
- **A partial CAS object is never recorded staged** — publish goes through the 02-09
  temp+fsync+re-hash+atomic-rename core; `objects.state` flips to `staged` only after a
  successful publish; never-stage-known discards the redundant temp.
- **Sensitive never lost** — a sensitive-hit file is teed and `objects.sensitive=1` /
  `FLAG_SENSITIVE` set even when it matches a skip rule (D2-04).
- **scan unchanged (D2-11)** — `scan_drive`/`commands/scan.py` untouched; Task 3 proves scan
  writes zero CAS objects and zero objects/classifications rows.

## Deviations from Plan

### Auto-fixed / auto-added (Rules 2 & 3)

**1. [Rule 3 - Blocking] The fused tee-write primitive lives in `cas/store.py`, not `scan/capture.py`.**
- **Found during:** Task 1 (NFR-1 static audit design).
- **Issue:** `tests/unit/test_no_source_write.py` statically forbids any write-mode `open()` in
  `src/diskarchiver/` except the sanctioned `cas` package. A fused hash+tee in `scan/capture.py`
  would need `open(tmp, "wb")` and trip the audit.
- **Fix:** Added `cas.store.hash_and_tee_temp` (the destination-writer package already exempted
  by the audit and proven source-read-only). `capture_drive` calls it and never opens a file for
  writing. `cas/store.py` was not in `files_modified`; this is the minimal correct home for the
  primitive. CAS store/tee regression (13 tests) still green.
- **Commit:** 31518b8.

**2. [Rule 3 - Blocking] `config.Config` had no `destination` field.**
- **Found during:** Task 2 (destination resolution). 02-08 explicitly flagged this gap.
- **Fix:** Added `Config.destination` + TOML load. Minimal, within scope; no acceptance weakened.
- **Commit:** 0ac6662.

**3. [Rule 3 - Blocking] `capture` removed from the not-yet-implemented stub assertions.**
- **Found during:** full-suite regression.
- **Issue:** `test_cli_verbs.py` asserted `capture` still prints "not yet implemented"; its
  `run()` is now implemented.
- **Fix:** Switched the stub test to `ingest` (still a stub) and omitted `capture` from the
  parametrization with a NOTE, mirroring the 02-08/10/11/14 precedent. `capture` stays asserted
  in `--help`.
- **Commit:** 5306216.

### Design choices within plan latitude
- **Per-entry skip = file-level `junk_always` only.** Directory-granularity skips are not
  determinable during a streaming walk without whole-drive context, so capture broad-tees
  everything non-junk and the 02-04 composition + 02-09 teed-then-skipped auto-clean reclaim
  directory skips post-walk (G1-safe: teeing more never loses data).
- **Both modes reach `classified`.** FUSED and INDEX-ONLY both run disposition composition;
  neither advances to `ingested` (FR-I5). Index-only stages zero objects and prints the deferred
  notice.
- **`tee_pool` accepted for API symmetry; the fused publish is inline.** The shipped 02-09
  `TeePool.submit` routes through `stage_object` (a source-copy path the plan forbids for
  capture), so capture's single-read publish uses `finalize_published_temp` inline; a shared
  `BoundedSemaphore` (`publish_slots`, sized to the tee worker budget) provides the §11.1
  cross-drive backpressure. Task 3 proves ≥3 concurrent captures share one writer + one bound
  without stall or deadlock.

## Threat Model Compliance
- **T-02-12-01 (source write):** capture opens sources read-only only; all writes are under the
  destination staging root via `cas`. Static audit + runtime source-immutability probe pass.
- **T-02-12-02 (scan mutation):** `capture_drive` is a new sibling; scan untouched; Task 3 proves it.
- **T-02-12-03 (concurrency thrash/race):** one `CatalogWriter` + one bounded publish budget;
  Task 3 runs 3 concurrent captures + a slow drive with no deadlock and no cross-drive stall.
- **T-02-12-04 (untracked lifecycle):** every status advance + generation open/interrupt is an
  `events.emit` dual-write; the capture-open/capture/capture-classified events are asserted timestamped.
- **T-02-12-05 (torn object staged):** publish via 02-09 finalize (re-hash + IntegrityError before
  rename); already_known discards the temp; no partial publish.
- **T-02-12-SC:** no package installs — stdlib + pinned blake3/click + intra-repo modules.

## Known Stubs
None. Full bundle `tree_instances` assembly (02-05 `assemble_tree_instance`) is intentionally NOT
wired here — capture sets `FLAG_CONTAINER` per-entry (the container signal in scope), and TM
`tree_instances` are recorded post-walk by the guarded 02-07 detector. Full bundle-tree persistence
is not in this plan's acceptance criteria and is left to a later placement/materialization pass.

## Verification
- `uv run pytest -q tests/unit/test_capture_pipeline.py tests/integration/test_capture_command.py tests/integration/test_capture_purity_concurrency.py` → **13 passed** (primary gate).
- `uv run pytest -q -m "not slow and not hardware and not benchmark"` → **332 passed, 6 deselected** (no regression; scan/CAS/disposition suites green).
- `uv run ruff check` on all touched source + test files → clean (line-length 100, py313).
- Grep gates: no source write-mode `open(` in `scan/capture.py` (only method-style
  `ExifBatch.open()`); `finalize_published_temp` present (delegated, not reimplemented);
  4× `writer.submit` (the one writer).

## Self-Check: PASSED
- Files verified on disk: `scan/capture.py`, `commands/capture.py`, `cas/store.py`,
  `config.py`, `test_capture_pipeline.py`, `test_capture_command.py`,
  `test_capture_purity_concurrency.py`, `test_cli_verbs.py`.
- Commits verified in git: 31518b8 (Task 1), 0ac6662 (Task 2), 5306216 (Task 3).
