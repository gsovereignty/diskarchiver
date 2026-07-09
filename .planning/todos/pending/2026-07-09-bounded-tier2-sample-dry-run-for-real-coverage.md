---
created: 2026-07-09T00:05:40.245Z
title: Bounded Tier-2 sample dry-run against live MLX for a real coverage number
area: general
files:
  - src/diskarchiver/commands/classify.py
  - src/diskarchiver/classify/coverage.py
---

## Problem

Tier-1 classify on the real ADATA corpus placed 0/65,380 and `--coverage`
reported a vacuous 0.0% (0/0) — because the FR-C2 ≥80% bar measures over
*dispositioned-keep* objects and **no Tier-2 disposition pass has run**. We have
never exercised disposition + Tier-2 placement end-to-end against a real
localhost LLM on real data, so there is no real coverage number and no live
proof the Tier-2 pipeline works beyond the mock.

Running full Tier-2 on all 65,380 objects is ~36 h at the measured ~31 tok/s —
too slow for a dry run.

## Solution

Run a **bounded** Tier-2 pass (a few hundred objects, NOT the full 65k) against
the live MLX endpoint (`diskarchiver.toml` → `[llm]` openai_compat, PID-run MLX
server) to exercise disposition + placement end-to-end and produce a *real*
coverage number.

- Need a way to cap the Tier-2 batch size — check whether `classify --tier2`
  already supports a limit/sample; if not, that bounding is part of this task.
- Pick a representative sample across kinds (images, docs, audio, video,
  archives) rather than the first N.
- After it runs, `classify adata --coverage` should show a non-vacuous FR-C2
  number (some keep verdicts now exist).
- This is the true pilot dry-run: confirms the localhost model, grammar-
  constrained JSON, retry ladder, and catalog writes all work on real data.

Depends on: live MLX endpoint (see memory `mlx-endpoint-setup`), the
`catalog_adata.sqlite` corpus (memory `adata-example-corpus-state`).
