---
created: 2026-07-09T02:20:00.000Z
title: "coverage/taxonomy-fit report is Tier-1-only — add Tier-2 placement metrics for the label-free gate"
area: general
files:
  - src/diskarchiver/classify/coverage.py
  - src/diskarchiver/commands/classify.py
---

## Problem

`classify --coverage` (and `taxonomy_fit_report`) query `tier='rule'` placements
ONLY (`coverage._PLACEMENT_VOLUME_SQL`, `_PLACED_KEEP_SQL`). Tier-2 LLM placements
(`tier='llm'`) are invisible to it. After the bounded dry-run (quick `260709-c73`)
placed **300 objects via the LLM**, `--coverage` still reported `0.0% (0/64903)` and
an all-zero per-bucket/taxonomy-fit table — because those 300 rows are `tier='llm'`,
not `tier='rule'`.

That's correct for the FR-C2 *Tier-1* bar, but it means the operational quality
metrics the **label-free M2 gate** depends on — auto-placement rate, review-queue
size, per-bucket Tier-2 volume — cannot be read from `--coverage` at all. (Ref:
`2026-07-09-run-m2-pilot-as-label-free-gate` — signals #3 taxonomy-fit / review-queue.)

## Solution

Add Tier-2-aware reporting (a `--tier2`/`--all-tiers` variant of `--coverage`, or a
new report) surfacing over `tier='llm'` placements:

- **Auto-placement rate** — fraction placed with confidence ≥ `placement_min_confidence`
  AND a confident second-level (`dest_suggestion` contains `/`) vs top-level-only →
  review (D3-13). Dry-run measured: 176/300 confident second-level, 124/300 review;
  236/300 ≥0.70 confidence.
- **Per-bucket Tier-2 volume** — same shape as the Tier-1 per-bucket table, over llm rows.
- **Review-queue size** — the needs-review count (the label-free gate's quality signal).

Keep the FR-C2 Tier-1 number as-is (it's a distinct, correct measurement); this adds
the Tier-2 view alongside it. This is a prerequisite for reading the label-free gate
metrics off real data.
