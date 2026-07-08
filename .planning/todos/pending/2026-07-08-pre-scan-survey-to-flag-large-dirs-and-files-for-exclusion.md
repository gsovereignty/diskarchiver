---
created: 2026-07-08T08:15:39.130Z
title: Pre-scan survey to flag large dirs/files for exclusion
area: general
files:
  - src/diskarchiver/commands/scan.py
  - src/diskarchiver/scan/walk.py
  - src/diskarchiver/scan/exclude.py
---

## Problem

Exclusions currently have to be known up front: `scan --exclude PATTERN`
(shipped in quick task 260708-iw6) skips reading/hashing matched paths, but the
user only *discovers* which huge/irrelevant trees exist by starting a scan and
watching it — or by manually poking around the drive. Real example (ADATA drive,
this session): a full `.bitcoin` node (~9k block files) and two large `.dmg`
disk images (~145 GB) dominated the drive; the first scan spent time hashing
`.bitcoin` before the user knew to exclude it. There's no cheap "what's big here
before I commit to hashing ~1 TB?" step.

## Solution

Add a metadata-only **survey pass** the user runs BEFORE the real scan, to
surface exclusion candidates:

- A `scan --survey` / `--dry-run` mode (or a separate `survey <slug>` verb) that
  does a read-only, **metadata-only** walk (reuse `scan/walk.py` — `stat` only,
  NO byte reads / NO BLAKE3), aggregating size + file-count per directory
  subtree and collecting the top-N largest individual files.
- Print a ranked report: largest directory subtrees (by bytes and by file
  count) and largest files, so the user can eyeball what to skip.
- Optionally emit ready-to-paste `--exclude` patterns (or write them into
  `[scan].exclude` in the config) — feeds the existing `ExcludeMatcher` /
  `--exclude` feature directly.
- Read-only; ideally no catalog writes (a pure preview), or a clearly-labelled
  lightweight preview row set that the real scan supersedes.

Design notes / open questions:
- Byte-lex walk cost on ~50 M files is non-trivial even metadata-only — consider
  bounding/streaming the aggregation, and whether the survey should honor an
  existing `[scan].exclude` so re-surveys after adding excludes are cheaper.
- Relationship to the completeness proof (G1): a survey is advisory only; it
  does NOT record coverage. The real `scan` (with the chosen `--exclude`s) is
  what produces the hash/error/excluded accounting.
- Could double as the input to the FR-C8-style run estimator (project scan
  wall-clock from surveyed bytes before committing).
