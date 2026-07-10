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

## Decisions (from `/gsd-quick` discussion + iterations, 2026-07-10)

1. **Layering axis** = *Pipeline stages* (refined through four iterations to):
   L1 Scan → L2 Unit lock-in (NEW) → L3 Select → L4 Dedup → L5 Ingest/CAS →
   L6 Classify-rules → L7 Classify-LLM → L8 Plan → L9 Materialize →
   L10 Verify+Retire → L11 Watch → L12 Photos (stretch).
2. **Existing work** = *Keep done, relayer the rest*: preserve completed phases
   (Phase 1 / M0 scan+catalog, Phase 3 / M2 classification) as-is; restructure only
   the remaining/unstarted work into the layered model.
3. **Scope** = *Proposal first*: draft the layered structure as a proposal document
   for review. **Change nothing** in `ROADMAP.md` / `PROJECT.md` / `REQUIREMENTS.md`
   until the proposal is approved.
4. **Splits requested during review**: keep/skip verdict separate from CAS copying;
   classify split algorithmic vs LLM; plan split from materialize; Photos moved to
   trailing stretch goal.
5. **Unit lock-in layer** (user): directories that must retain complete internal
   structure (e.g. codebases with vendored images) are locked before select/dedup;
   **nesting rule = outermost lock wins** (inner units travel with their parent).

## Task list

- [x] Produce `260710-rpl-PROPOSAL.md` — the layered-structure proposal, honest
      trade-off analysis, exact list of artifact edits that would follow approval,
      and a recommendation. No live planning artifacts modified.

## Out of scope (until approval)

- Editing `ROADMAP.md`, `PROJECT.md`, `REQUIREMENTS.md`, or `STATE.md`.
- Re-opening or re-running any completed phase.
