---
phase: 01-walking-skeleton
plan: 05
subsystem: scan-signals
tags: [python, sqlite, walk, blake3, puremagic, exiftool, exif, tdd, fr-s1, fr-s5]

# Dependency graph
requires:
  - "01-01: full §10 files schema incl. M0-in-scope signal columns (path_raw BLOB, mime, kind, exif JSON) + flags bitfield; single-writer CatalogWriter"
  - "01-02: thin scan pipeline (walk -> hash -> single writer) with FILE_UPSERT_SQL; WalkEntry dataclass"
  - "01-04: pipeline health_monitor + hash_fn seams (unchanged, reused as-is)"
provides:
  - "scan.walk: full FR-S1 fidelity — NFC path + path_raw (raw bytes only when differ, G-4), birthtime, flags (symlink/hidden/hardlink-dup/container/sensitive), intra-scan (st_dev,st_ino) hardlink-dup seen-set, realpath+visited-dir loop/off-volume guards"
  - "scan.signals.sniff_mime — magic-byte MIME via puremagic from a bounded leading buffer (extensions never trusted, A2)"
  - "scan.signals.sniff_text_encoding — UTF-8/BOM/legacy single-byte (cp1252/latin-1) discrimination, chardet-free"
  - "scan.signals.derive_kind — coarse kind (image/video/audio/text/archive/document/other) from MIME with text/binary fallback"
  - "scan.signals.ExifBatch — one long-lived exiftool -stay_open process (PyExifTool ExifToolHelper) extracting selective EXIF/QuickTime tags; graceful degradation when exiftool is absent/broken (G-13 philosophy)"
  - "scan.pipeline: populates files.mime/kind/exif inline in the hash pass (W4 in-scope); FLAG_CONTAINER set from magic-byte kind==archive"
affects: [01-06, 01-07, 02-*]

# Tech tracking
tech-stack:
  added: ["puremagic (magic-byte MIME)", "PyExifTool / exiftool -stay_open (EXIF)"]
  patterns:
    - "Every FR-S5 signal is captured in the same read-only pass as the hash — a bounded leading buffer (HEADER_SNIFF_BYTES) drives MIME + encoding, so no source re-read/re-attach is ever needed (single-touch G2)"
    - "MIME is decided by magic bytes, never the extension (A2); derive_kind falls back to a text/binary decision when there is no magic-byte hit (plain text has none)"
    - "One exiftool -stay_open process per drive scan, created lazily on the first image/video and reused for all media (never a per-file spawn, Pitfall 7)"
    - "exiftool absence/failure degrades to exif=None (mirrors SMART 'unavailable' never-healthy, G-13) — a missing external binary never aborts a scan"
    - "Intra-scan hardlink-dup uses a per-walk (st_dev,st_ino) seen-set: first observation canonical, 2nd+ flagged; directory recursion guarded by realpath volume-containment + a visited-dir inode set (HFS+ dir-hardlink loop/escape safety)"

key-files:
  created:
    - src/diskarchiver/scan/signals.py
    - tests/unit/test_signals.py
    - tests/integration/test_scan_fixture.py
  modified:
    - src/diskarchiver/scan/walk.py
    - src/diskarchiver/scan/pipeline.py

key-decisions:
  - "Text-encoding and selective EXIF are persisted in the files.exif JSON column (a signal grab-bag: {\"encoding\": ...} for text, selective tags for media). The M0 schema has no dedicated encoding column and this plan creates no migration (R-OQ2), so the JSON column carries the signal — queryable, and classification never re-reads the source (FR-S5)."
  - "The container flag is set in the pipeline from the magic-byte kind==archive, not in the walk and not from the extension — the walk cannot know content type, and extensions lie (A2). FLAG_CONTAINER is defined in walk.py for a single bitfield source of truth and OR'd in once the signal is known."
  - "MIME/encoding are sniffed from a separate bounded leading read (HEADER_SNIFF_BYTES=8192) rather than literally the BLAKE3 mmap buffer, because the hasher uses update_mmap (no exposed buffer, keeps the FR-S2/B5 multithread path). The intent — no re-attach, bounded, read-only, single drive touch — is fully preserved (T-05-02)."
  - "ExifBatch supports an injectable executable so tests (and misconfigured hosts) can point at a working exiftool; production defaults to the on-PATH binary."

requirements-completed: [FR-S1, FR-S5]

# Metrics
duration: ~20min
completed: 2026-07-06
---

# Phase 1 Plan 05: Walk Fidelity + Inline Content Signals Summary

**The "capture everything once" slice: the walk now records full FR-S1 fidelity (NFC + raw-byte path, birthtime, and a symlink/hidden/hardlink-dup/container flags bitfield with an intra-scan `(st_dev,st_ino)` seen-set plus realpath loop/off-volume guards), and a new `signals.py` extracts every FR-S5 content signal inline in the hash pass — magic-byte MIME (`puremagic`), UTF-8-vs-legacy text-encoding, a coarse `kind`, and selective EXIF/QuickTime through one long-lived `exiftool -stay_open` process — populating the M0 `mime`/`kind`/`exif` columns so classification never needs the source drive again.**

## Performance

- **Duration:** ~20 min
- **Completed:** 2026-07-06
- **Tasks:** 2 (both TDD)
- **Files:** 3 created, 2 modified

## Accomplishments

- **Full FR-S1 walk fidelity (Task 1, TDD).** `scan/walk.py` already carried NFC/`path_raw`/birthtime/symlink; this plan adds the `hardlink-dup` flag via an intra-scan `(st_dev, st_ino)` seen-set (first observation canonical, 2nd+ flagged — B6/Q-30), defines the full `FLAG_*` bitfield (`SYMLINK`/`HIDDEN`/`HARDLINK_DUP`/`CONTAINER`/`SENSITIVE`), and hardens directory recursion with a `realpath` volume-containment check plus a visited-directory `(st_dev,st_ino)` set so an HFS+ directory hardlink or symlinked directory can never loop or escape the source volume (Pitfall 5 / T-05-01 / V12). Symlinks remain recorded-and-flagged but never resolved or traversed. Verified by `tests/integration/test_scan_fixture.py` (NFD→NFC+non-NULL `path_raw`; hardlink 2nd-obs flagged; off-volume symlink flagged, target never walked; size/mtime match; birthtime non-NULL on macOS).
- **Inline FR-S5 content signals (Task 2, TDD).** New `scan/signals.py`: `sniff_mime` (magic-byte MIME via `puremagic`, extension never trusted), `sniff_text_encoding` (BOM + UTF-8 + cp1252/latin-1, chardet-free), `derive_kind` (image/video/audio/text/archive/document/other with a text/binary fallback for magic-less plain text), and `ExifBatch` — a context-managed wrapper around one long-lived PyExifTool `ExifToolHelper` (`-stay_open`) that extracts selective `DateTimeOriginal`/`CreateDate`/`Make`/`Model`/GPS/dims/`ContentIdentifier` tags and degrades to `None` if exiftool can't start (G-13 philosophy). Verified by a per-format corpus (`tests/unit/test_signals.py`): JPEG→`image/jpeg`+non-empty EXIF (`DateTimeOriginal`/`Make`), PNG→`image/png`, a PNG-bytes-as-`.txt` mislabel still sniffs `image/png`, UTF-8 vs Latin-1 encodings differ, unrecognized binary→`None`, and one `ExifBatch` handles multiple files against a single process.
- **Pipeline populates the M0 signal columns (W4).** `scan/pipeline.py` now sniffs each regular file's bounded leading buffer for `mime`/`kind`/encoding in the hash pass (no re-open), sets `FLAG_CONTAINER` for archives, lazily opens one `ExifBatch` per drive on the first media file, and writes `files.mime`/`kind`/`exif` through the single writer (`FILE_UPSERT_SQL` extended). EXIF/encoding are stored as JSON text via parameterized `?` SQL — never interpolated (T-05-03 / V5).
- **Verification.** New tests: `test_scan_fixture.py` (5) + `test_signals.py` (6). Full fast suite `uv run pytest -m "not slow and not hardware"` = **76 passed** (was 65); `ruff check` clean across `src` + `tests`. An end-to-end sanity run confirmed a text file lands `kind=text, exif={"encoding":"utf-8"}` and a PNG lands `mime=image/png, kind=image`.

## Task Commits

1. **Task 1 (RED): failing fixture-tree walk test** — `a0e8cf3` (test)
2. **Task 1 (GREEN): full FR-S1 walk fidelity (hardlink-dup + loop/off-volume guards)** — `9525245` (feat)
3. **Task 2 (RED): failing per-format FR-S5 signal corpus** — `75abf88` (test)
4. **Task 2 (GREEN): inline FR-S5 content signals + pipeline population** — `41bcc7d` (feat)

**Plan metadata:** (this docs commit)

## Files Created/Modified

- `src/diskarchiver/scan/signals.py` — MIME/encoding/kind sniffers + `ExifBatch` (-stay_open, graceful degradation)
- `tests/unit/test_signals.py` — per-format corpus incl. a perl-wrapper fixture that runs a shebang-broken exiftool
- `tests/integration/test_scan_fixture.py` — NFD/hardlink/off-volume-symlink/size/mtime/birthtime fixture-tree assertions
- `src/diskarchiver/scan/walk.py` — hardlink-dup seen-set, full flag bitfield, realpath+visited-dir loop/off-volume guards
- `src/diskarchiver/scan/pipeline.py` — inline signal capture, `mime`/`kind`/`exif` column population, `FLAG_CONTAINER`

## Decisions Made

- **`files.exif` is the M0 signal grab-bag.** Text encoding (`{"encoding": ...}`) and selective media EXIF both live in the `exif` JSON column because the M0 schema has no dedicated encoding column and this plan writes no migration (R-OQ2). The signal is persisted and queryable — classification never re-reads the source (FR-S5).
- **Container flag from content, not extension.** `FLAG_CONTAINER` is OR'd in the pipeline from `kind==archive` (magic bytes), not guessed in the walk from a (lying) extension (A2). The constant is defined once in `walk.py` as the single bitfield source of truth.
- **Bounded header read, not the mmap buffer.** The hasher uses `update_mmap` (no exposed buffer, preserves the FR-S2/B5 multithread path), so signals sniff a separate bounded 8 KiB leading read. The safety intent (no re-attach, bounded, read-only, single touch) is fully preserved (T-05-02).

## Deviations from Plan

### Auto-fixed / necessary adjustments

**1. [Rule 2 - Missing critical functionality] Pipeline modified to populate mime/kind/exif.**
- **Found during:** Task 2 (the plan's must-have "the M0 signal columns mime/kind/exif are now populated by scan").
- **Issue:** `pipeline.py` was not in the plan's `files_modified`, but the signal columns can only be populated by the pipeline that hashes each file; `FILE_UPSERT_SQL` did not include `mime`/`kind`/`exif`.
- **Fix:** Extended `FILE_UPSERT_SQL` and `scan_drive` to sniff the leading buffer, extract EXIF via a lazily-created `ExifBatch`, and write the three columns. Existing pipeline seams (`health_monitor`, `hash_fn`) are unchanged; signal capture defaults on but is gated by `sniff_signals` for callers that want the bare walk.
- **Files modified:** `src/diskarchiver/scan/pipeline.py`
- **Commit:** `41bcc7d`

**2. [Rule 3 - Blocking, environment] exiftool shebang broken on this host.**
- **Found during:** Task 2 verification.
- **Issue:** The installed `exiftool` is a Perl script whose shebang points at a removed interpreter (`/usr/bin/perl5.30`), so invoking it directly fails with `FileNotFoundError`; PyExifTool could not start a `-stay_open` process.
- **Fix (test-scoped, no production/system change):** `test_signals.py` resolves a runnable exiftool — it uses the PATH binary if it runs, else writes a tiny `#!/bin/sh … exec perl <script>` wrapper into a temp dir and passes it to `ExifBatch(executable=...)`. Production code is unchanged (defaults to the on-PATH `exiftool`); `ExifBatch` already degrades to `exif=None` if exiftool can't start. No system files were modified.
- **Files modified:** `tests/unit/test_signals.py`
- **Commit:** `41bcc7d`

## Authentication Gates

None.

## Threat Surface Notes

All plan `<threat_model>` mitigations are implemented and tested:
- **T-05-01 (symlink/dir-hardlink escapes the volume):** `os.scandir(follow_symlinks=False)`; symlinks flagged, never resolved/traversed; directory recursion gated by `realpath` volume-containment + a visited-inode set (`test_off_volume_symlink_flagged_never_traversed`).
- **T-05-02 (DoS — huge/crafted media):** only regular files are hashed/sniffed; MIME/encoding come from a bounded 8 KiB buffer; exiftool runs as an external process over read-only inputs and `ExifBatch.extract` never raises on malformed media.
- **T-05-03 (injection via crafted filename/EXIF):** parameterized `?` SQL throughout; EXIF/encoding stored as JSON text, never string-interpolated (V5).
- **T-05-04 (GPS/PII in files.exif):** accepted for M0 per the register — captured signals live only in the local catalog; sensitive-material handling is M1 (FR-S11).

No new trust boundaries or security surface beyond the plan's register.

## Known Stubs

None. EXIF extraction on this host runs only via the test's perl wrapper because the system `exiftool` shebang is broken; production code uses the on-PATH binary and degrades to `exif=None` when it is absent/broken (documented, correct degradation — mirrors the SMART-`unavailable` posture, G-13). Real-corpus EXIF/QuickTime validation against actual media drives (and confirming the host exiftool once its interpreter is repaired, or `brew reinstall exiftool`) remains the in-phase manual gate per 01-VALIDATION.md.

## Next Phase Readiness

- Plan 01-06 (resumable scan + read-error capture + no-source-write audit) builds on the same `scan_drive` loop; the `sniff_signals`/`exif_batch` seams are additive and stable.
- The populated `mime`/`kind`/`exif` + `flags` columns feed Phase 2 disposition/dedup and classification directly — the M0 "capture once" goal is met.

## Self-Check: PASSED

- All 3 created + 2 modified files verified present on disk.
- All four task commits verified in `git log`: `a0e8cf3`, `9525245`, `75abf88`, `41bcc7d`.
- Plan verification: 76 tests pass (`-m "not slow and not hardware"`); ruff clean; acceptance greps satisfied (`walk.py`: `follow_symlinks=False`, `path_raw|normalize`; `signals.py`: `puremagic`, `stay_open|ExifTool`); artifact minimums met (signals.py 224≥40, test_signals.py 138≥30, test_scan_fixture.py 110≥25).

---
*Phase: 01-walking-skeleton*
*Completed: 2026-07-06*
