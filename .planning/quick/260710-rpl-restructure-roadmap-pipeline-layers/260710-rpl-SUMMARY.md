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

- Layering axis: **pipeline stages**. M1 split into three stages per user request
  (separate keep/skip verdict from CAS copying): L1 Scan → **L2 Select** →
  **L3 Dedup** → **L4 Ingest/CAS** → L5 Classify → L6 Plan+Materialize → L7 Photos →
  L8 Verify+Retire → L9 Watch.
- Existing work: **keep completed phases done, relayer only the remainder.**
- Scope: **proposal only** — approval gates any rewrite.

## Key findings in the proposal

1. The pivot is **smaller than it sounds**: the pipeline order ≈ the existing milestone
   spine, so no work is reordered. What changes is emphasis (depth-first per stage) and
   the completion gate (corpus-wide stage completion, not demonstrable milestone).
2. The reframe **exposes a real latent bug**: L5 (Classify / M2) was built before
   L2–L4 (M1), so it ran against the raw catalog — metadata-only placement,
   Tier-1 0% coverage (scan-kind vs rule-pack vocab mismatch), no dedup. L5's "done" is
   **provisional** and needs a re-run against L4's staged CAS keep-set. Recommended a
   reconciliation step (align scan-kind vocab + metadata/EXIF pass) in L2's gate.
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
