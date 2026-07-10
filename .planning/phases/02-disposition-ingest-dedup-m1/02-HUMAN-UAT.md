---
phase: 02-disposition-ingest-dedup-m1
status: pending-human
created: 2026-07-07
note: >-
  All items below have automated fixture-based equivalents that are GREEN. These
  confirm the same behavior on real hardware / a real corpus, which the CI
  environment cannot provide. Phase 2 verification is PASSED without them; they
  are end-of-phase confirmations, not blockers.
---

> **Superseded 2026-07-10 by the verification reset (quick 260710-k1r).** All completion /
> verification claims in this document are VOID; the items below are historical reference only.
> Re-verification happens from scratch under the L1–L13 pipeline-layer gates. See
> `.planning/ROADMAP.md`.

# Phase 2 — Human UAT Checklist (real hardware / real corpus)

These were planned as `<human-check>` items in plans 02-07, 02-08, 02-12, 02-13, 02-15.
Each has a passing fixture-based automated equivalent; run these on real hardware to
close the loop before retiring any physical drive.

| # | Check | Requirement | How to run | Automated equivalent (green) |
|---|-------|-------------|-----------|------------------------------|
| 1 | `preflight-dest` PASSes on the real external APFS SSD | FR-I7, NFR-10 | Mount the destination SSD, set `destination` in config, run `diskarchiver preflight-dest` — confirm no FATAL capability and the EXDEV atomic-rename check passes across `staging/`/`INGEST/`/`archive/` | `tests/integration/test_preflight_dest.py` |
| 2 | ≥3 real drives capture concurrently at ≤1.3× the slowest | NFR-13 | Attach ≥3 USB drives, run concurrent `capture`, compare wall-clock to the slowest solo drive; verify one slow/unplugged drive never stalls the others (single-writer holds) | `tests/integration/test_multivolume.py` (≈0.96× on fixtures) |
| 3 | Sensitive recall on a real wallet/key corpus | FR-S11 | Seed a drive with the D2-09 named-tool artifacts (BIP39/Monero seeds, KDBX, JKS, BDB, browser-extension vaults), run `capture`; confirm every artifact is `objects.sensitive=1`, force-kept, never logged in clear | `tests/unit/test_sensitive.py` (labelled corpus, 30 tests) |
| 4 | Time Machine on a real APFS/HFS+ backup disk | FR-S12 | Attach a real TM disk on macOS w/ Full Disk Access; confirm `diskutil apfs listSnapshots` enumeration + read-only `mount_apfs -s`, one protected `tree_instances(kind='backup:time-machine')` per snapshot, and bytes-hashed ≈ used capacity (~1× read, closes OR-8) | `tests/unit/test_time_machine.py` (13 tests) |
| 5 | NFR-4 `dupes` <30s on real workstation hardware at scale | NFR-4 | Run the `benchmark`-marked scale gate on the target workstation | `tests/integration/test_scale_bench.py` (<30s in CI; full test 74s incl. bulk load) |
| 6 | Real ≥10-drive campaign produces a coherent dup-factor report | FR-Q1/Q2/Q3 | Capture+ingest ≥10 real drives, run `dupes` and `report <kind>`; sanity-check cross-drive duplicate factor and novelty | `tests/integration/test_dedup.py` |
