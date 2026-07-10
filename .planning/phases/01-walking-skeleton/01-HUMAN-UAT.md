---
status: partial
phase: 01-walking-skeleton
source: [01-VERIFICATION.md]
started: 2026-07-06T14:13:31Z
updated: 2026-07-06T14:13:31Z
---

> **Superseded 2026-07-10 by the verification reset (quick 260710-k1r).** All completion /
> verification claims in this document are VOID; the items below are historical reference only.
> Re-verification happens from scratch under the L1–L13 pipeline-layer gates. See
> `.planning/ROADMAP.md`.

## Current Test

[awaiting human testing]

## Tests

### 1. Two-drive concurrent throughput benchmark (NFR-3)
expected: Run `scan` against two real USB3 SSD drives concurrently (set `DISKARCHIVER_BM_DRIVE1`/`DISKARCHIVER_BM_DRIVE2`). Each drive sustains its own sequential read speed (≥250 MB/s) and the aggregate catalog writer rate is ≥5k rows/s (SPEC §15 M0 gate, NFR-3). The hardware-marked benchmark lives at `tests/integration/test_throughput_bm.py`.
result: [pending]

### 2. Real-hardware SMART prefail gate (FR-D5)
expected: Attach a real drive with a genuine SMART prefail/failing status (or a controlled fault-injection USB enclosure). attach resolves the drive's `/dev/diskN` node, prints a prominent prefail warning, flags the device `suspect`, and `scan` refuses to run without `--accept-risk`. (The code-level blocker is fixed and proven against a fixture in `tests/integration/test_smart_gate.py`; this item is physical-hardware confirmation only.)
result: [pending]

## Summary

total: 2
passed: 0
issues: 0
pending: 2
skipped: 0
blocked: 0

## Gaps
