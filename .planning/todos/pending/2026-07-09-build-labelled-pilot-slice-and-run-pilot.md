---
created: 2026-07-09T00:05:40.245Z
title: Build a labelled pilot slice from the ADATA corpus and run pilot
area: general
files:
  - src/diskarchiver/classify/pilot.py
  - src/diskarchiver/commands/classify.py
---

## Problem

The M2 gate artifact is the `pilot` run (D3-10 bars, D3-11 threshold
calibration, NFR-7 projection), but it needs a **labelled gold slice** — a JSON
list of `{id, stage, gold_disposition|gold_category}` records keyed to real
catalog object hashes. We now have a real corpus (`catalog_adata.sqlite`,
65,380 unique objects) but no labelled slice, so `pilot` has never run on real
data (only the mock).

## Solution

Build a labelled pilot slice from the ADATA objects, then
`diskarchiver pilot --labelled <slice.json> --json` against the live MLX
endpoint.

- Scaffold a **slice generator**: pull a representative sample of real objects
  from `catalog_adata.sqlite` (read-only), emit the JSON skeleton with `id` (hex
  hash / `tree:<hex>`) + `stage` prefilled, leaving `gold_*` for a human to fill.
- Human labels the gold answers (the irreducible manual step).
- Run `pilot --labelled`, review the D3-10 bars (ZERO unreviewed disposition
  false-skips, ~90% placement) + the NFR-7 projection, calibrate D3-11
  thresholds into `[classify]`.
- Then `pilot --feedback` to mine corrections into exemplars + candidate rules.

Note: overlaps with the bounded Tier-2 dry-run todo — the dry run proves the
pipeline works; this produces the actual scored gate evidence. Sequence: dry run
first, then labelled pilot. Depends on the live MLX endpoint (memory
`mlx-endpoint-setup`) and the corpus (memory `adata-example-corpus-state`).
This is the concrete on-real-data version of Phase 3 HUMAN-UAT item 1 (NFR-7).
