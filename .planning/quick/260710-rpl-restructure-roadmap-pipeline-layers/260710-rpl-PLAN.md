---
quick_id: 260710-rpl
slug: restructure-roadmap-pipeline-layers
date: 2026-07-10
status: proposal-only
---

# Quick Task 260710-rpl: Restructure roadmap to pipeline-stage layers

## Task

Change the project's planning structure from a **walking-skeleton / vertical-MVP**
model (7 phases mapped 1:1 to the SPEC §15 milestone spine M0–M6, each an end-to-end
demonstrable slice) to a **pipeline-stage layered** model, where each layer is a stage
of the data pipeline built and run to completion across the whole corpus before the
next layer begins.

## Decisions (from `/gsd-quick` discussion, 2026-07-10)

1. **Layering axis** = *Pipeline stages*: L1 Scan+Catalog → L2 Select+Dedup →
   L3 Classify → L4 Plan+Materialize → L5 Photos → L6 Verify+Retire → L7 Watch.
2. **Existing work** = *Keep done, relayer the rest*: preserve completed phases
   (Phase 1 / M0 scan+catalog, Phase 3 / M2 classification) as-is; restructure only
   the remaining/unstarted work into the layered model.
3. **Scope** = *Proposal first*: draft the layered structure as a proposal document
   for review. **Change nothing** in `ROADMAP.md` / `PROJECT.md` / `REQUIREMENTS.md`
   until the proposal is approved.

## Task list

- [x] Produce `260710-rpl-PROPOSAL.md` — the layered-structure proposal, honest
      trade-off analysis, exact list of artifact edits that would follow approval,
      and a recommendation. No live planning artifacts modified.

## Out of scope (until approval)

- Editing `ROADMAP.md`, `PROJECT.md`, `REQUIREMENTS.md`, or `STATE.md`.
- Re-opening or re-running any completed phase.
