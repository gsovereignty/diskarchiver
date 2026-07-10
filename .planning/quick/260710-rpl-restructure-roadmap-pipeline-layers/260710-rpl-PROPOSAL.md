# Proposal: Restructure the roadmap from a walking skeleton to pipeline-stage layers

**Status:** DRAFT v4 — for review. Nothing in `ROADMAP.md` / `PROJECT.md` / `REQUIREMENTS.md`
has been changed. Approve before any live artifact is rewritten.
**Date:** 2026-07-10 · **Quick task:** 260710-rpl
**Revision history:** v1 seven layers 1:1 with milestones · v2 M1 split into
Select/Dedup/Ingest · v3 M2 split rules/LLM, M3 split plan/materialize, Photos → stretch ·
v4 NEW Unit lock-in layer (L2) generalizing FR-F2/FR-S7/S8 to arbitrary structural units.

---

## 1. What you have today (walking skeleton / vertical MVP)

`ROADMAP.md` currently declares:

> *"Mode: Vertical MVP — each phase is an end-to-end slice, not a horizontal layer."*
> *"Each phase ends at a working, demonstrable capability with its own gate."*

Seven phases map **1:1 onto the SPEC §15 milestone spine (M0→M6)**. Each is a thin
end-to-end slice: it builds *just enough* of every concern to reach a demonstrable,
G1-gated milestone you could in principle stop at.

| Phase | Milestone | Scope | Status |
|-------|-----------|-------|--------|
| 1 | M0 | Read-only resumable scan + BLAKE3 catalog, identity gate, health, status | **Complete** (2026-07-06) |
| 2 | M1 | Selection (keep/skip) + CAS ingest w/ write-path verify + dedup | Not started |
| 3 | M2 | Two-tier classification (rules + local LLM), label-free gate | **Code-complete** (verified `human_needed`; awaiting live pilot) |
| 4 | M3 | Reviewed move-plan → verified archive by atomic rename | Not started |
| 5 | M4 | Date-organized photos, companion-file pairing | Not started |
| 6 | M5 | Per-drive verification proofs + retirement certificates | Not started |
| 7 | M6 | Continuous `INGEST/` watcher, integrity sweeps, cross-OS | Not started |

Note the actual execution order already broke the spine: **M2 was built before M1.**
That is a signal the walking-skeleton framing has been more aspirational than real —
which is part of why a layered reframe fits.

---

## 2. The proposed model (pipeline-stage layers)

Reframe the roadmap so each unit of work is a **stage of the data pipeline**, built and
run to completion **across the whole corpus** before the next stage begins. Completion
of a layer is judged by *"this stage fully processes the entire corpus and its outputs
are stable"* — not by *"this milestone is demonstrable end-to-end."*

| Layer | Stage | Absorbs | Status |
|-------|-------|---------|--------|
| **L1** | Scan + Catalog | M0 (Phase 1) | **Done** (kept as-is) |
| **L2** | **Unit lock-in** (structural-unit detection + human lock) | **NEW** — generalizes FR-S7/S8/C9/C10/F2 | Not started — **next** |
| **L3** | Select (keep/skip verdict, unit keep-dominance) | M1 (Phase 2, part) | Not started |
| **L4** | Dedup (unit-aware uniques + novelty reports) | M1 (Phase 2, part) | Not started |
| **L5** | Ingest / CAS (copy unique keep-set) | M1 (Phase 2, part) | Not started |
| **L6** | Classify — algorithmic (Tier-1 rules + taxonomy) | M2 (Phase 3, part) | **Done, provisional** — the 0%-coverage blocker lives here; see §4 |
| **L7** | Classify — LLM (Tier-2 local-only remainder) | M2 (Phase 3, part) | **Done, provisional** — live dry-run proven (300/300); label-free gate run pending; see §4 |
| **L8** | Plan (move-plan compile + human review/approve) | M3 (Phase 4, part) | Not started |
| **L9** | Materialize (verified archive by atomic rename; units intact) | M3 (Phase 4, part) | Not started |
| **L10** | Verify + Retire | M5 (Phase 6) | Not started |
| **L11** | Living Archive (watch/ingest) | M6 (Phase 7) | Not started |
| **L12** | Photos *(stretch goal)* | M4 (Phase 5) | Not started — trailing, optional |

The milestone bundles decompose as follows; Photos is demoted to a trailing stretch goal:

- **NEW → L2 (Unit lock-in)** — see §3b. Identify directory trees that must retain
  their complete internal structure (codebases, app/photo bundles, Time Machine sets,
  disk-image contents, companion groups), propose them, and have the human **lock**
  them before any downstream stage can split them.
- **M1 → L3/L4/L5** — a keep/skip *decision* (catalog-only, cheap, honoring unit
  keep-dominance), a uniqueness *analysis* (catalog-only, over BLAKE3 hashes,
  unit-aware), and a *copy* into content-addressed storage (I/O-bound, write-path
  re-hash verified). Deliberate order: lock units → decide → find uniques → copy only
  the uniques (never copy a dupe).
- **M2 → L6/L7** — deterministic Tier-1 rules (re-runnable, `rule_id`-audited, the ≥80%
  coverage target FR-C1/C2) separate from the Tier-2 local-LLM remainder (FR-C3/C4/C5,
  NFR-7/NFR-11). This split matches reality: the two halves have *different* blockers
  today (L6 = kind-vocab mismatch; L7 = live gate run) and different cost models
  (L6 is cheap and re-runnable at will; L7 is the compute-budgeted stage). L6
  corpus-wide completion directly shrinks L7's input — the biggest NFR-7 lever. Locked
  units classify as one object (tree verdicts, already built as Q-20/FR-C9 machinery).
- **M3 → L8/L9** — compiling + human-approving the move-plan (reviewable, diffable,
  cheap to regenerate) separate from materializing it (atomic renames + re-hashed
  copies, the irreversible-feeling step). The G5 "tool proposes; human disposes"
  boundary sits exactly between L8 and L9.
- **M4 → L12 (stretch)** — date-organized `memories/` becomes an optional final
  reorganization layer rather than a blocking pipeline stage. See the flag in §4b.

Requirement coverage is preserved (each layer inherits its milestone's FR/NFR subset),
with two exceptions to be explicit about: FR-F1–F5 move to stretch status with M4, and
**L2 adds genuinely new scope** — the SPEC treats units as auto-detected kinds
(bundles, containers, TM trees) but has no generic project-tree detection and no
explicit human lock gate. Approving this structure means adding a new FR (or extending
FR-S7/S8) in `REQUIREMENTS.md`.

> **Dedup placement is the one open sub-decision.** Content-addressed storage dedups *by
> construction* (one stored object per hash), so L4 could instead be folded into L3
> (catalog-only analysis alongside the verdict) or into L5 (report at copy time). It is
> broken out here because the "which objects are unique" answer is what makes L5 cheap.
> Say the word to fold it either direction if you'd prefer one fewer layer.

---

## 3. Honest read: this is a smaller pivot than it sounds

**The sequence barely changes.** diskarchiver's domain *is* a linear pipeline
(scan → lock units → select → dedup → ingest → classify-rules → classify-LLM → plan →
materialize → verify/retire → watch). So "pipeline-stage layers" lands in essentially
the **same order** as the milestone spine — the M1/M2/M3 splits just make those arrows
their own layers, the Unit layer makes an implicit SPEC concept explicit, and Photos
drops out of the critical path entirely (stretch, at the end).

If you were hoping "layers" would let you parallelize or resequence the remaining work,
it won't — the data dependencies are strict. Its real value here is **honesty of
framing** (it matches how the work is actually being executed) and **surfacing the
classify-before-select ordering bug** below.

1. **Emphasis** — depth-first per stage (process the whole corpus through one stage)
   instead of breadth-first thin (a slice that touches every stage).
2. **The completion gate** — each layer gates on *corpus-wide stage completion +
   output stability*, replacing the *demonstrable-milestone* gate.

### 3b. The Unit lock-in layer (L2) — semantics

"Can't be deduped apart" decomposes into four distinct guarantees, only one of which
is about storage:

1. **Storage (unchanged):** CAS still stores one blob per hash. A vendored image that
   also exists standalone elsewhere is stored **once**.
2. **Selection (L3):** a file inside a locked unit cannot be skipped on the grounds
   that its content exists elsewhere — the unit's keep verdict dominates (extends the
   existing Q-20 keep-dominance from TM trees to all locked units).
3. **Dedup accounting (L4):** unit-internal files are counted as *part of the unit*,
   not reported as free-floating duplicates; whole-unit duplication is still detected
   via `tree_hash` (two identical copies of the same codebase *do* dedup as a unit).
4. **Placement (L8/L9):** materialization reproduces the unit's full internal tree at
   its archive location. Duplicate content that must appear both inside a unit and
   standalone is placed twice — first placement by atomic rename, subsequent by
   re-hashed copy, which is *exactly* the FR-P4 mechanism that already exists.

**Detection + lock workflow (G5-shaped: tool proposes, human disposes):**

- Auto-detected candidates, ranked: VCS roots (`.git`/`.hg`/`.svn`), package manifests
  (`package.json`, `pyproject.toml`, `Cargo.toml`, `pom.xml`, `Makefile`+`src/`),
  macOS bundles (`*.app`, `*.photoslibrary`, …), Time Machine trees, disk-image
  contents — plus FR-F2 companion groups as **micro-units** (RAW+JPEG, HEIC+MOV,
  video+THM, XMP/AAE), which collapses the photo special case into this machinery.
- High-confidence classes (VCS roots, bundles, TM) auto-lock by rule; ambiguous trees
  go to a ranked human review list with bulk approve — at 50M raw files there may be
  thousands of candidates, so per-item review must not be the only path.
- **Nesting rule (DECIDED, user 2026-07-10):** outermost lock wins for placement;
  inner units are recorded but travel with their parent (a codebase inside a TM
  snapshot moves as part of the TM set).
- Locks are recorded in the catalog (`tree_instances` — the table already stubbed in
  Phase 1 with "parent table arrives Phase 2") keyed by `tree_hash`, so they are
  re-runnable and auditable like every other verdict.

**Gate (corpus-wide):** unit detection has run over the entire catalog; every
auto-lock rule's output and every human decision is recorded; a re-run proposes no new
un-reviewed candidates; no downstream stage may split a locked unit.

---

## 4. What the reframe exposes: L6/L7 (Classify) are done against the wrong input

Under a pipeline-stage model, **L6/L7 (Classify) consume L5's deduped, staged CAS
keep-set** (produced by L2 units → L3 select → L4 dedup → L5 ingest). But Phase 3 / M2
was executed *before* M1, against the raw catalog. Concretely, from `STATE.md` and the
pending todos:

- **Metadata-only placement** — classification ran with "no CAS" (no staged content
  excerpts), because L5's ingest/staging doesn't exist yet. (Hits L7 most — content
  excerpts are the LLM's input signal.)
- **Tier-1 coverage is 0% (an L6 blocker)** — recorded `files.kind` vocabulary doesn't
  intersect the rule-pack's fine-grained keys, so Tier-1 places 0 objects and the NFR-7
  projection blows past its ceiling (661h vs 336h). Flagged as *"the top M2 blocker,"*
  and it is **upstream** of the LLM (a scan/select-layer concern).
- **Dedup not applied** — classify ran over the full catalog, not the unique-object
  remainder L4 would produce.
- **Units not locked** — Tier-2 tree verdicts exist (Q-20), but generic units
  (codebases) were never identified, so per-file classification may have placed unit
  members independently.

The L6/L7 split makes the two provisional stories distinct:

- **L6 (algorithmic)** is *blocked* — 0% coverage until the kind-vocab reconciliation.
  Cheap to re-run once fixed.
- **L7 (LLM)** is *proven but ungated* — the live dry-run placed 300/300 against real
  MLX, but the label-free M2 gate run (NFR-7 projection) and NFR-11 two-adapter parity
  are still pending, and its eventual full run should consume only what L6 leaves over
  (post-L4 uniques, post-L6 remainder — the NFR-7 budget depends on both).

**Implication:** both classify layers' "done" is *provisional*. Keeping them marked done
(per your choice) is fine for bookkeeping, but the layered roadmap should record that
**L6 and L7 need a re-run against L5's CAS keep-set** once L2–L5 land. This is arguably
the biggest *benefit* of the reframe — it makes an already-latent dependency explicit
instead of leaving it buried in caveats.

Recommended treatment: mark L6/L7 **"Done (provisional — re-run against L5 keep-set)"**
and fold a small reconciliation step into the L3 gate (align scan-kind vocabulary with
the rule-pack; run a metadata/EXIF enrichment pass) so the eventual L6 re-run actually
hits its coverage target and L7's NFR-7 projection becomes honest.

### 4b. Photos-as-stretch: two constraints stay on the critical path

Moving Photos (M4) to a trailing stretch layer is coherent — G1 (provable retirement)
never depended on *date-organized* photos, only on photos being **archived and
verified somewhere**. Under this structure, photos/videos flow through L6–L9 like any
other object and land in the general taxonomy; L12 later *reorganizes* them into
`memories/{photos,videos}/YYYY/YYYY-MM-DD/` (mechanically, a taxonomy-migration plan à
la FR-D7/P6 — regenerate in-archive moves, no re-staging). Two FR-F constraints cannot
wait for L12, though:

1. **FR-F2 companion pairing (RAW+JPEG, video+THM, HEIC+MOV Live Photos, XMP/AAE)** —
   now subsumed by L2: companion groups are locked as **micro-units**, and the generic
   L4/L9 unit guarantees (never deduped apart, placed together) do the rest. Nothing
   photo-specific remains on the critical path beyond the L2 companion-group rules.
2. **EXIF-date capture** — L12's date organization needs EXIF dates recorded at scan
   or enrichment time (the same metadata pass §4 already recommends for L6's vocab
   fix, bound to L3's gate). Cheap to carry; expensive to backfill. This matters
   because drives may be **physically retired (L10) before L12 ever runs** — anything
   L12 needs must be in the catalog/CAS by then.

With those two carried forward, retiring drives before Photos runs is safe.

---

## 5. Trade-offs you are accepting

| | Walking skeleton (current) | Pipeline layers (proposed) |
|---|---|---|
| **Shippability** | Each milestone is demonstrable; could stop early | G1 "retire a drive with proof" only exists at **L10** — late |
| **Risk profile** | End-to-end validated on thin slices early | Full-corpus compute front-loaded per stage before downstream validates its usefulness |
| **Matches reality?** | No — M2 was built before M1 | Yes — mirrors actual execution |
| **Gate clarity** | "Is the milestone demonstrable?" | "Did the stage process the whole corpus with stable output?" |

**Why the shippability loss is cheap here:** this is a single-user, weeks-long *campaign*,
not an incrementally-shipped product. And G1 (provable drive retirement) is inherently a
*late-pipeline* property — you cannot prove a drive fully archived until archive + verify
exist regardless of framing. So losing intermediate shippability costs little.

**The front-loading risk is real and worth a mitigation:** running a full-corpus stage
(e.g. classify ~20M unique objects) before the next stage confirms the output is useful
can waste large compute. Mitigation — keep the existing **pilot + estimator** mechanisms
(FR-C8 run estimator, NFR-7 projection, 1k-object pilot) as *intra-layer* gates, and add
an optional **canary-drive** smoke pass (one representative drive pushed through all
layers first) before committing a full-corpus run of any expensive layer.

---

## 6. Exactly what would change if you approve

Nothing below is done yet. On approval, the follow-up task would edit:

1. **`ROADMAP.md`**
   - Overview: replace the milestone-spine narrative and the `Mode: Vertical MVP` line
     with a pipeline-layer description.
   - Rename Phase Details → Layer Details (L1–L12), preserving each layer's Goal,
     Requirements, and existing plan history; add the new L2 (Unit lock-in) layer;
     split M1 across L3/L4/L5, M2 across L6/L7, M3 across L8/L9; mark L12 (Photos)
     stretch.
   - Rewrite each layer's **Success Criteria** as a *corpus-wide stage-completion gate*,
     e.g.:
     - **L2 (Units):** detection run over the whole catalog; auto-lock rules + human
       review decisions recorded in `tree_instances`; re-run proposes nothing new
       un-reviewed; companion groups locked as micro-units.
     - **L3 (Select):** every catalogued object has a keep/skip verdict; sensitive/TM
       forced-keep honored; unit keep-dominance enforced; scan-kind vocab aligned to
       the rule-pack + metadata/EXIF pass done (so L6's re-run hits coverage and L12
       has dates).
     - **L4 (Dedup):** unit-aware unique-object set + per-drive novelty/dupes reports
       stable across a re-run (NFR-4 timing met); no locked unit split.
     - **L5 (Ingest/CAS):** the full unique keep-set is copied into CAS and re-hashed
       from the destination; no partial object recorded as staged; interrupted copy
       resumes.
     - **L6 (Classify-rules):** Tier-1 places ≥80% of the unique keep-set, re-runnable,
       every hit `rule_id`-audited (FR-C1/C2); locked units classified as single
       objects.
     - **L7 (Classify-LLM):** the post-L6 remainder classified within the NFR-7
       ceiling; label-free gate passed; NFR-11 parity proven.
     - **L8 (Plan):** every classified object appears in a compiled, reviewed,
       human-approved move-plan (deterministic collisions, diffable artifact); units
       planned as intact subtrees.
     - **L9 (Materialize):** the whole approved plan materialized + hash-verified;
       idempotent/resumable; locked units' internal trees reproduced intact; duplicate
       content appearing in multiple placements handled by FR-P4 re-hashed copy.
   - Mark L1 **Done**, L6 and L7 **Done (provisional — re-run against L5 keep-set)**.
   - Keep the Progress table; relabel Phase→Layer.

2. **`PROJECT.md`**
   - Update the Key Decision that records *"each phase is an end-to-end vertical MVP
     slice with its own gate"* to reflect the pipeline-layer model (add a dated decision
     entry rather than silently rewriting history).

3. **`REQUIREMENTS.md`**
   - Add the new unit-lock requirement (new FR or an FR-S7/S8 extension): structural
     units are detected, human-locked, and never split by selection, dedup, or
     materialization; companion groups are micro-units.
   - Verify (don't rewrite) that the FR/NFR→layer mapping still covers every
     requirement; fix any phase-number references to layer labels; mark FR-F1–F5
     stretch (with the §4b carve-outs: FR-F2 folds into L2 micro-units; EXIF-date
     capture binds L3's metadata pass).

4. **`STATE.md`**
   - Update the `Current focus` / `Current Position` wording to layer vocabulary and note
     L6/L7's provisional status. (Bookkeeping only — no status regressions.)

I would **not** re-open, re-run, or revert any completed phase.

---

## 7. Recommendation

**Approve, with the L6/L7-provisional treatment in §4 and the §4b carve-outs.** The
reframe is low-cost, matches how the project is actually being executed, and its
concrete payoffs are (a) making the classify-before-select dependency explicit and
(b) the Unit lock-in layer, which turns scattered per-kind unit rules (bundles, TM,
companions) into one auditable, human-gated concept that also covers codebases. Just go
in clear-eyed that it does **not** change the remaining work order much (L2 Units then
L3 Select are next), it **does** defer the G1 shippability property to L10, and L2 is
**net-new scope** that needs a requirements addition, not just a reshuffle.

If you'd rather not lose the milestone framing entirely, a **hybrid** is available: keep
the layer sequence and corpus-wide gates, but retain a single end-to-end **canary-drive**
acceptance run as a standing cross-layer gate — you get the layered emphasis *and* an
early end-to-end signal.

---

## 8. Your call

- **Approve as-is** → I run a follow-up task to apply the §6 edits.
- **Approve the hybrid** (layers + canary-drive gate) → same, plus a cross-layer canary gate.
- **Adjust** → tell me which layer boundaries or gates to change.
- **Drop it** → keep the walking-skeleton roadmap; I archive this proposal.
