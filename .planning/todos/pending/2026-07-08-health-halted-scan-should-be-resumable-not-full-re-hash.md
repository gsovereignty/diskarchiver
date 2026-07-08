---
created: 2026-07-08T19:41:53.505Z
title: Health-halted scan should be resumable, not a full re-hash
area: general
files:
  - src/diskarchiver/commands/scan.py
  - src/diskarchiver/scan/pipeline.py
---

## Problem

When the drive-health monitor trips (e.g. a >300 s single-read hang on a bad
sector), the scan halts and its `scans` row is marked **`halted-health`**. The
resume logic in `commands/scan.py` only continues generations whose status is
`IN ('running','interrupted')`, so `halted-health` is NOT resumable — re-running
`scan <slug>` opens a brand-new generation and **re-hashes the entire drive from
scratch**.

Hit live this session (ADATA, slug `adata`): the scan halted on a single junk
11.8 GB PhotoRec over-carve file (`Recovered/recup_dir.34/f931951718_pid_0.ts`)
after successfully hashing **80,362 files / 523 GB**. Recovering the small
remaining tail (rest of `Recovered/` + `facebook`/`key`/`sync`) would have cost
a full ~2.5 h re-hash of the 523 GB already done. That's exactly backwards for
the failing/marginal media this tool exists to evacuate — a health halt is when
you MOST want to keep already-captured work and pick up where you left off.

## Solution

Make a `halted-health` generation resumable the same way `interrupted` is
(catalog-as-checkpoint, D-13/D-14): on re-scan, CONTINUE the halted generation,
skip paths already finished (hash OR error OR excluded_reason — the existing
`skip_paths` predicate already covers all three), and carry on from the frontier.

Design points / open questions:
- Include `'halted-health'` in the resume-eligible status set in
  `commands/scan.py` (the `SELECT ... WHERE status IN (...)` query).
- The blocking sector will just re-trip the halt immediately on resume unless
  handled. Options: (a) require/auto-apply `--accept-risk` on a resume-after-halt
  so it pushes past (recording the bad file as a read-error per G1), or (b) let
  the user `--exclude` the offending path before resuming, or (c) record the
  halt-causing path so resume skips re-reading it and flags it for review.
  Probably: resume skips already-done, and the user adds `--exclude <bad path>`
  (or `--accept-risk`) to get past the specific bad sector — no full re-hash.
- Keep the audit trail honest: the resumed generation should record WHY it was
  halted and that it was resumed (events row), so the completeness proof still
  shows the bad region as accounted-for (read-error or reviewed-exclusion), never
  a silent gap.
- Interaction with the freshly-shipped graduated health profile (quick 260708-lrh)
  and `--exclude` (quick 260708-iw6) — both are the tools this todo leans on.
