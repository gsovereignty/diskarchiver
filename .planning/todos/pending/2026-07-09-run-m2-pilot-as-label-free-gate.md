---
created: 2026-07-09T00:05:40.245Z
updated: 2026-07-09T00:15:00.000Z
title: Run the M2 pilot as a label-free gate (no hand-labelled gold)
area: general
files:
  - src/diskarchiver/classify/pilot.py
  - src/diskarchiver/commands/pilot.py
  - src/diskarchiver/classify/rule_agreement.py
  - src/diskarchiver/classify/coverage.py
---

## Problem

The M2 gate artifact is the `pilot` run (D3-10 bars, D3-11 threshold
calibration, NFR-7 projection). The original framing said it needs a **labelled
gold slice** — a human filling `gold_disposition`/`gold_category` for a sample of
real objects. That contradicts a product principle: **the end product must never
require the user to label data.** The runtime already honours this — the LLM
*proposes*, the human *approves* in the normal review queue (G1), and
`pilot --feedback` harvests those approve/correct actions passively into
exemplars + candidate rules. So a separate hand-labelling task is both
off-principle and, for 60k context-less recovered JPEGs, not reliably doable by
anyone.

`score_pilot` / `calibrate_thresholds` in `pilot.py` are the only pieces that
consume `Labelled` gold. Everything else the gate needs is already label-free.

## Solution

Reframe the M2 gate as **label-free evidence streams**; drop the mandatory
hand-labelled slice. Concrete gate = four already-coded label-free signals + one
small new scorer + one policy line:

1. **NFR-7 throughput** — `pilot.project_nfr7`, pure measurement (tokens/s ×
   corpus). Already label-free. ✅
2. **FR-C2 Tier-1 coverage ≥80%** — `coverage.tier1_coverage`. Already
   label-free. ✅
3. **D3-12 taxonomy fit / review-queue size** — `coverage.taxonomy_fit_report`
   `poorly_fitting` (auto-placed vs. routed-to-review). Already label-free. ✅
4. **D3-10 zero *unreviewed* disposition false-skips** — make it **structural,
   not measured**: don't auto-accept a skip below a conservative
   `disposition_skip_min_confidence`; route it to review. G1 already requires
   every skip to enter a reviewed exclusion manifest before a drive retires, so
   "unreviewed false-skip" is impossible by construction. Policy/threshold line,
   no labels. (Verify the skip auto-accept path enforces this.)
5. **Placement quality without gold** — NEW `classify/rule_agreement.py`: on the
   subset of objects that carry BOTH a deterministic rule verdict (Tier-1
   placement / disposition rule) AND an LLM verdict, score agreement rate. Rules
   are free ground truth (weak supervision) on the decidable part of the corpus.
   Report agreement %, disagreements sampled for inspection. Context-less JPEGs
   have no rule signal → excluded (nothing can auto-label them; they're the
   review-queue population, measured by #3).

Reframe the placement bar from *measured accuracy* to **auto-placement rate**
(fraction clearing threshold with a valid second-level) — the operationally
meaningful number for a browsable archive where misplacements are cheap/migratable
(FR-P6). Accuracy on the decidable subset comes from #5.

Keep `score_pilot`/`Labelled` as an OPTIONAL path (fixtures/dev use), not a gate
prerequisite. The shipped mock golden fixtures still validate the machinery once,
developer-authored, never user-authored.

Sequence: bounded Tier-2 dry-run first (todo
`2026-07-09-bounded-tier2-sample-dry-run-for-real-coverage` — already yields #1–3
on real data), then add `rule_agreement.py` (#5), then wire the label-free gate
report + threshold policy (#4) into `commands/pilot.py`. Then `pilot --feedback`
mines corrections into exemplars/rules — the product's passive learning loop.

Tradeoff, stated plainly: we give up a single measured "placement is X% correct
across the whole corpus" number in exchange for (a) a structural G1 safety
guarantee that doesn't depend on a representative label set and (b) label-free
operational quality metrics. Given G1, that's the correct trade.

Depends on: live MLX endpoint (memory `mlx-endpoint-setup`), corpus (memory
`adata-example-corpus-state`). This is the on-real-data version of Phase 3
HUMAN-UAT item 1 (NFR-7).
