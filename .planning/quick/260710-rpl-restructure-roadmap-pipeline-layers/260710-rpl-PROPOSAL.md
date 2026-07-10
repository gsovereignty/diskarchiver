# Proposal: Restructure the roadmap from a walking skeleton to pipeline-stage layers

**Status:** DRAFT — for review. Nothing in `ROADMAP.md` / `PROJECT.md` / `REQUIREMENTS.md`
has been changed. Approve before any live artifact is rewritten.
**Date:** 2026-07-10 · **Quick task:** 260710-rpl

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

Reframe the roadmap so each unit is a **stage of the data pipeline**, built and run to
completion **across the whole corpus** before the next stage begins. Completion of a
layer is judged by *"this stage fully processes the entire corpus and its outputs are
stable"* — not by *"this milestone is demonstrable end-to-end."*

| Layer | Stage | Absorbs | Status |
|-------|-------|---------|--------|
| **L1** | Scan + Catalog | M0 (Phase 1) | **Done** (kept as-is) |
| **L2** | Select (keep/skip verdict) | M1 (Phase 2, part) | Not started — **next** |
| **L3** | Dedup (unique objects + novelty reports) | M1 (Phase 2, part) | Not started |
| **L4** | Ingest / CAS (copy unique keep-set) | M1 (Phase 2, part) | Not started |
| **L5** | Classify | M2 (Phase 3) | **Done, provisional** — see §4 |
| **L6** | Plan + Materialize archive | M3 (Phase 4) | Not started |
| **L7** | Photos | M4 (Phase 5) | Not started |
| **L8** | Verify + Retire | M5 (Phase 6) | Not started |
| **L9** | Living Archive (watch/ingest) | M6 (Phase 7) | Not started |

**M1 / Phase 2 is now split across three layers (L2–L4)** — a keep/skip *decision*
(catalog-only, cheap), a uniqueness *analysis* (catalog-only, over BLAKE3 hashes), and
a *copy* into content-addressed storage (I/O-bound, write-path re-hash verified). The
order is deliberate: decide → find uniques → copy only the uniques (never copy a dupe).

Requirement coverage is preserved (each layer inherits its milestone's FR/NFR set — the
M1 set FR-D4/S6–S12/I1–I8/Q1–Q3/… now distributes across L2/L3/L4), so no requirement is
orphaned by the reframe.

> **Dedup placement is the one open sub-decision.** Content-addressed storage dedups *by
> construction* (one stored object per hash), so L3 could instead be folded into L2
> (catalog-only analysis alongside the verdict) or into L4 (report at copy time). It is
> broken out here because the "which objects are unique" answer is what makes L4 cheap.
> Say the word to fold it either direction if you'd prefer 8 layers instead of 9.

---

## 3. Honest read: this is a smaller pivot than it sounds

**The sequence barely changes.** diskarchiver's domain *is* a linear pipeline
(scan → select → dedup → ingest → classify → plan → materialize → verify → retire →
watch). So "pipeline-stage layers" lands in essentially the **same order** as the
milestone spine — the split of M1 into L2/L3/L4 just makes three of those arrows their
own layers. The reframe does not reorder work; it changes two things:

1. **Emphasis** — depth-first per stage (process the whole corpus through one stage)
   instead of breadth-first thin (a slice that touches every stage).
2. **The completion gate** — each layer gates on *corpus-wide stage completion +
   output stability*, replacing the *demonstrable-milestone* gate.

If you were hoping "layers" would let you parallelize or resequence the remaining work,
it won't — the data dependencies are strict. Its real value here is **honesty of
framing** (it matches how the work is actually being executed) and **surfacing the
classify-before-select ordering bug** below.

---

## 4. The one thing this reframe exposes: L5 (Classify) is done against the wrong input

Under a pipeline-stage model, **L5 (Classify) consumes L4's deduped, staged CAS
keep-set** (produced by L2 select → L3 dedup → L4 ingest). But Phase 3 / M2 was executed
*before* M1, against the raw catalog. Concretely, from
`STATE.md` and the pending todos:

- **Metadata-only placement** — classification ran with "no CAS" (no staged content
  excerpts), because L2's ingest/staging doesn't exist yet.
- **Tier-1 coverage is 0%** — recorded `files.kind` vocabulary doesn't intersect the
  rule-pack's fine-grained keys, so Tier-1 places 0 objects and the NFR-7 projection
  blows past its ceiling (661h vs 336h). Flagged as *"the top M2 blocker,"* and it is
  **upstream** of the LLM (a scan/select-layer concern).
- **Dedup not applied** — classify ran over the full catalog, not the unique-object
  remainder L2 would produce.

**Implication:** L5's "done" is *provisional*. Keeping it marked done (per your choice)
is fine for bookkeeping, but the layered roadmap should record that **L5 will need a
re-run against L4's CAS keep-set** once L2–L4 land. This is arguably the biggest *benefit*
of the reframe — it makes an already-latent dependency explicit instead of leaving it
buried in caveats.

Recommended treatment: mark L5 **"Done (provisional — re-run against L4 keep-set)"** and
fold a small reconciliation step into the L2 gate (align scan-kind vocabulary with the
rule-pack; run a metadata/EXIF enrichment pass) so the eventual L5 re-run actually hits
its coverage and NFR-7 targets.

---

## 5. Trade-offs you are accepting

| | Walking skeleton (current) | Pipeline layers (proposed) |
|---|---|---|
| **Shippability** | Each milestone is demonstrable; could stop early | G1 "retire a drive with proof" only exists at **L8** — late |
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
   - Rename Phase Details → Layer Details (L1–L9), preserving each layer's Goal,
     Requirements, and existing plan history; split the M1 requirement set across
     L2/L3/L4.
   - Rewrite each layer's **Success Criteria** as a *corpus-wide stage-completion gate*,
     e.g.:
     - **L2 (Select):** every catalogued object has a keep/skip verdict; sensitive/TM
       forced-keep honored; scan-kind vocab aligned to the rule-pack + metadata/EXIF
       pass done (so L5's re-run hits coverage).
     - **L3 (Dedup):** unique-object set + per-drive novelty/dupes reports stable across
       a re-run (NFR-4 timing met).
     - **L4 (Ingest/CAS):** the full unique keep-set is copied into CAS and re-hashed
       from the destination; no partial object recorded as staged; interrupted copy
       resumes.
   - Mark L1 **Done**, L5 **Done (provisional — re-run against L4 keep-set)**.
   - Keep the Progress table; relabel Phase→Layer.

2. **`PROJECT.md`**
   - Update the Key Decision that records *"each phase is an end-to-end vertical MVP
     slice with its own gate"* to reflect the pipeline-layer model (add a dated decision
     entry rather than silently rewriting history).

3. **`REQUIREMENTS.md`**
   - Verify (don't rewrite) that the FR/NFR→layer mapping still covers every requirement;
     fix any phase-number references to layer labels.

4. **`STATE.md`**
   - Update the `Current focus` / `Current Position` wording to layer vocabulary and note
     L3's provisional status. (Bookkeeping only — no status regressions.)

I would **not** re-open, re-run, or revert any completed phase.

---

## 7. Recommendation

**Approve, with the L3-provisional treatment in §4.** The reframe is low-cost, matches
how the project is actually being executed, and its concrete payoff is making the
classify-before-select dependency explicit — which is genuinely the most valuable thing
here. Just go in clear-eyed that it does **not** change the remaining work order (L2 is
still next) and it **does** defer the G1 shippability property to L6.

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
