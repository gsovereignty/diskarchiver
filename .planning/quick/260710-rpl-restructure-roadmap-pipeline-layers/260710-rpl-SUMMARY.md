---
quick_id: 260710-rpl
slug: restructure-roadmap-pipeline-layers
date: 2026-07-10
status: complete
outcome: proposal-delivered-awaiting-approval
---

# Summary: 260710-rpl — Restructure roadmap to pipeline-stage layers

## What was done

Produced a proposal document (`260710-rpl-PROPOSAL.md`) for pivoting the roadmap from
the walking-skeleton / vertical-MVP model to a pipeline-stage layered model. Per the
discussion decision **"proposal first,"** no live planning artifact was modified —
`ROADMAP.md`, `PROJECT.md`, `REQUIREMENTS.md`, and `STATE.md` are untouched.

## Decisions captured

- Layering axis: **pipeline stages**, refined across three user iterations
  (split M1 select/dedup/ingest; split M2 rules/LLM; split M3 plan/materialize;
  Photos → trailing stretch): L1 Scan → **L2 Select** → **L3 Dedup** →
  **L4 Ingest/CAS** → **L5 Classify-rules** → **L6 Classify-LLM** → **L7 Plan** →
  **L8 Materialize** → L9 Verify+Retire → L10 Watch → **L11 Photos (stretch)**.
- Existing work: **keep completed phases done, relayer only the remainder.**
- Scope: **proposal only** — approval gates any rewrite.

## Key findings in the proposal

1. The pivot is **smaller than it sounds**: the pipeline order ≈ the existing milestone
   spine, so no work is reordered. What changes is emphasis (depth-first per stage) and
   the completion gate (corpus-wide stage completion, not demonstrable milestone).
2. The reframe **exposes a real latent bug**: L5/L6 (Classify / M2) were built before
   L2–L4 (M1), so they ran against the raw catalog — metadata-only placement,
   Tier-1 0% coverage (scan-kind vs rule-pack vocab mismatch), no dedup. Both are
   **provisional** and need a re-run against L4's staged CAS keep-set; the L5/L6 split
   separates the two provisional stories (L5 blocked on vocab; L6 proven live but
   ungated). Recommended a reconciliation step (align scan-kind vocab + metadata/EXIF
   pass) in L2's gate.
   Photos-as-stretch carve-outs (§4b): FR-F2 companion pairing binds L3 (dedup) and
   L8 (materialize); EXIF-date capture binds L2's metadata pass — drives may be
   retired (L9) before L11 runs, so L11's inputs must be in the catalog/CAS by then.
3. Trade-off: G1 provable-retirement shippability moves to L6 (late), but that is cheap
   for a single-user campaign and G1 is inherently a late-pipeline property anyway.
4. Front-loaded full-corpus compute risk — mitigate with the existing pilot/estimator
   (FR-C8/NFR-7) as intra-layer gates plus an optional canary-drive smoke pass.

## Next step (awaiting user)

User to choose: approve as-is · approve hybrid (layers + canary-drive gate) · adjust
boundaries/gates · drop. On approval, a follow-up task applies the §6 edits to
`ROADMAP.md` / `PROJECT.md` / `REQUIREMENTS.md` / `STATE.md`.

## Files

- `260710-rpl-PLAN.md`
- `260710-rpl-PROPOSAL.md` (deliverable)
- `260710-rpl-SUMMARY.md`
