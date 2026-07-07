# Phase 2 — Wave Execution Orchestration Plan (post-/clear handoff)

**Created:** 2026-07-07
**For:** a fresh "controller" agent started after `/clear`. This document is self-contained — you do
not need any prior conversation context. Read it top to bottom, then execute.

**Origin:** `/gsd-autonomous --to phase 2`. Phase 2 (M1) is fully **planned and verified** (15 plans,
6 waves, plan-checker PASSED). This document defines a controller/worker harness the user explicitly
requested for the *execution* stage:

> One fresh-context subagent per wave, waves run **sequentially**, each reports back to the main
> controller, and the controller stays lean — it deploys new subagents to fix any problems that
> arise, rather than doing the heavy work itself.

**Scope boundary (`--to phase 2`):** Execute + verify Phase 2 ONLY. When Phase 2 verification passes,
**STOP**. Do NOT run the milestone lifecycle (audit/complete/cleanup) and do NOT advance to Phase 3 —
not all 7 milestone phases are done, so the lifecycle does not apply.

---

## 0. Roles

- **Controller (you, the main agent after /clear):** the supervisor. You process waves 1→6 **one at
  a time, in order**. For each wave you spawn worker subagent(s), collect their structured reports,
  decide pass/fail, dispatch fixer subagents for any failure, and only advance to the next wave once
  the current wave is fully green. You stay lean: you do NOT write feature code yourself.
- **Wave worker (fresh subagent, `subagent_type: gsd-executor`):** executes ONE plan to completion —
  reads the PLAN.md, does the work, runs the plan's `<automated>` verify commands, commits atomically
  per task, and writes the plan's `SUMMARY.md`. Returns a structured report. One worker = one plan =
  fresh context. (A "wave" is the sequential boundary; within a wave you may run several workers, one
  per plan — see §3 for which run in parallel vs serial.)
- **Fixer (fresh subagent, `subagent_type: gsd-debugger` for red tests / logic bugs, or `gsd-executor`
  for incomplete work):** dispatched by the controller, scoped to ONE failing plan/task. Diagnoses,
  fixes, re-runs the verify, commits. Returns a structured report.

---

## 1. Environment / tooling (verified this session — use exactly this)

- Repo root: `/Users/gareth/git/diskarchiver`. Branch: `main`.
- GSD CLI is NOT on PATH. Invoke it as: `node "$HOME/.claude/get-shit-done/bin/gsd-tools.cjs" <command> …`
  (zsh does not word-split unquoted vars — always write `node "$GSD"`, where `GSD="$HOME/.claude/get-shit-done/bin/gsd-tools.cjs"`).
  Command form is `gsd-tools <command> <subcommand>` (e.g. `init phase-op 2`, `roadmap get-phase 2`),
  NOT `query <handler>`.
- Tech stack (locked, SPEC §7.2 / CLAUDE.md): Python 3.13 via **`uv`**, `blake3`, `pyexiftool`,
  `puremagic`, `click`, stdlib `sqlite3` (WAL, raw SQL, no ORM). Tests: **pytest**, run with
  `uv run pytest`. Lint: `ruff`. **NO new dependencies** without the user's explicit approval
  (D2-22 already decided: rule packs are TOML, no PyYAML).
- Commits: prefer `node "$GSD" commit "<msg>" --files <paths…>`. If that returns
  `commit_failed`/unstaged, fall back to `git add <specific paths>` then `git commit` — never
  `git add -A`/`.`. End every commit body with:
  `Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>`
- gsd-executor agents already write atomic per-task commits + SUMMARY.md themselves; if a worker did
  its own commits, the controller does not need to re-commit that plan.

---

## 2. Authoritative inputs (workers/fixers must read these)

Phase dir: `.planning/phases/02-disposition-ingest-dedup-m1/` (referred to below as `$D`).

- `$D/02-CONTEXT.md` — LOCKED user decisions D2-01..D2-22. Non-negotiable.
- `$D/02-RESEARCH.md` — technical patterns, pitfalls, Validation Architecture.
- `$D/02-PATTERNS.md` — each new file mapped to its Phase-1 analog + code excerpts.
- `$D/02-VALIDATION.md` — per-plan primary automated command + Wave-0 fixtures + manual-only items.
- `$D/02-PLAN-OUTLINE.md` — the wave/dependency manifest + the intra-wave file-overlap note.
- `$D/02-NN-PLAN.md` — the 15 plans themselves (the executor's contract).
- `SPEC.md` — the normative contract (§8.2–8.6.1, §10 schema, §11/§11.2, §15 M1 gate, §16 matrix).
- Phase-1 code under `src/diskarchiver/` — the base being extended (EXTEND, never migrate — R-OQ2).

**G1-critical invariants (must survive execution — call these out to every worker/fixer):**
no code path writes to a source drive (NFR-1/DD-5); a partial CAS object is never recorded `staged`
(FR-I4); a teed-then-skipped object is auto-cleaned from CAS and never counted as staged (D2-13);
sensitive material is never lost (recall-first, FR-S11); the catalog snapshot is never torn over the
last-good (NFR-5); `preflight-dest` hard-fails on EXDEV (FR-I8).

---

## 3. Wave sequence (execute in this exact order)

Dependency rule already satisfied: `wave = max(dep waves)+1`, acyclic. Execute wave N fully (all plans
green) before starting wave N+1.

| Wave | Plans | Parallel within wave? |
|------|-------|-----------------------|
| **1** | 02-01 (schema migration 002), 02-02 (TOML rule-packs + CLI verbs) | Parallel OK (disjoint files). |
| **2** | 02-03 (fixtures), 02-04 (disposition engine), 02-05 (bundles/containers/treehash), 02-06 (sensitive), 02-07 (Time Machine), 02-08 (preflight-dest) | Mostly parallel, with TWO serialization constraints (below). |
| **3** | 02-09 (CAS store/tee/cleanup), 02-10 (skip-manifest+Gate-1, adds migration 003), 02-11 (snapshot), 02-14 (dedup reports) | Parallel OK (disjoint: `cas/*`, `disposition/manifest`+`migrations`, `snapshot.py`, `dedup/*`). |
| **4** | 02-12 (`capture` fused verb) | Single plan. |
| **5** | 02-13 (`ingest` + `--pending` + snapshot auto-trigger) | Single plan. |
| **6** | 02-15 (NFR-4 scale + NFR-13 concurrency + M1 gate e2e) | Single plan. |

**Intra-wave serialization constraints (Wave 2 — MUST enforce):**
1. **02-07 and 02-08 both modify `src/diskarchiver/platform/base.py` + `platform/macos.py`** (additive).
   Run them **serially** (either order; suggest 02-08 then 02-07), never as two concurrent writers.
2. **02-04, 02-05, 02-07 each may create `src/diskarchiver/disposition/__init__.py`.** Guarded to be
   idempotent, but to be safe run 02-04 first (it establishes the package), then 02-05/02-06/02-07 can
   follow. 02-06 (sensitive) is file-disjoint otherwise.
   → Practical Wave-2 ordering: **02-03 ∥ 02-04 first**; then **02-05 ∥ 02-06 ∥ (02-08 → 02-07)**.

Because Wave 2 is six implementation plans, do NOT run it as a single worker context — spawn **one
worker per plan**, honoring the two serialization constraints above. All other waves: one worker per
plan is fine; single-plan waves are trivially one worker.

**Resume safety:** before spawning a worker for plan `02-NN`, check whether `$D/02-NN-SUMMARY.md`
already exists with `status: complete` (or the plan's commits are already in git log). If so, skip it —
it ran in a previous session. This makes the whole harness crash/-clear-resumable.

---

## 4. Controller loop (do this for each wave, waves 1→6)

For the current wave:

1. **Determine the plan set** and the run-order/parallelism from §3.
2. **Skip already-done plans** (§3 resume check).
3. **Spawn a fresh worker per remaining plan** (`subagent_type: gsd-executor`), respecting
   serialization. Give each worker the prompt in §5. Run file-disjoint workers in parallel (single
   message, multiple Agent calls); run serialized pairs one after the other.
4. **Collect every worker's structured report** (§5 return contract).
5. **Evaluate:**
   - All plans report `status: complete` with their verify green → **wave passed**. Commit any
     stragglers, then advance to the next wave.
   - Any plan reports `status: failed` / `blocked` / red verify → go to §6 (dispatch a fixer). Do NOT
     advance to the next wave until every plan in this wave is green.
6. **Between waves:** run the fast test tier once to catch cross-plan breakage:
   `uv run pytest -q -m "not slow and not hardware and not benchmark"`. If red, dispatch a fixer.

After Wave 6 passes → §7 (phase verification + stop).

---

## 5. Worker (gsd-executor) prompt contract

Spawn each with `subagent_type: "gsd-executor"`, `model: opus`, fresh context. Prompt skeleton:

```
Execute EXACTLY ONE plan for diskarchiver Phase 2: $D/02-NN-PLAN.md. Do not execute any other plan.

Read first (do not skip): $D/02-NN-PLAN.md, and the read_first files each task names. Also consult
$D/02-CONTEXT.md (LOCKED decisions D2-01..D2-22), $D/02-PATTERNS.md (your file's Phase-1 analog +
code excerpts), and SPEC.md sections the plan cites. EXTEND the existing catalog schema, never migrate
(R-OQ2). Locked stack — Python 3.13 via `uv`, stdlib sqlite3 raw SQL, NO new dependencies (rule packs
are TOML, D2-22).

Do the work task by task. After each task run its <automated> verify command (`uv run pytest …` etc.);
commit atomically per task with a conventional message ending in the Co-Authored-By trailer. Honor the
plan's <threat_model> and the G1 invariants (no source-drive writes; partial CAS object never staged;
teed-then-skipped auto-cleaned + tally-from-committed-truth; sensitive never lost; snapshot never torn;
preflight EXDEV-fatal). Do NOT weaken an acceptance criterion to make it pass.

When done, write $D/02-NN-SUMMARY.md (status, what shipped, key files, commits, any deviations, any
<human-check> items deferred). 

Return a structured report as the LAST thing you output:
## PLAN RESULT
plan: 02-NN
status: complete | failed | blocked
verify: green | red
commits: <count>
failing_tests: [<names if red>]
deviations: [<short notes>]
human_checks: [<items needing real hardware / the real APFS mount / real sensitive corpus>]
blockers: [<what you could not resolve, if blocked>]
```

Fill `02-NN`, and paste the plan's primary verify command from `$D/02-VALIDATION.md` into the prompt so
the worker knows the exact gate.

---

## 6. Fixer dispatch (controller spawns on any wave failure)

For each failing plan, spawn a fresh fixer scoped to that ONE failure. Choose the type:
- **Red tests / wrong behavior / crash** → `subagent_type: "gsd-debugger"`.
- **Incomplete or missing work** (task not finished, file not created) → `subagent_type: "gsd-executor"`
  re-pointed at the unfinished tasks.

Fixer prompt skeleton:

```
A Phase-2 plan failed during execution. Fix ONLY this problem; do not touch unrelated plans.

Plan: $D/02-NN-PLAN.md
Reported failure: <paste the worker's failing_tests / blockers / red verify verbatim>
Read the plan, the failing test(s), the relevant src/diskarchiver files, and $D/02-CONTEXT.md
(LOCKED decisions) + $D/02-PATTERNS.md. Diagnose root cause, fix it WITHOUT weakening acceptance
criteria or the G1 invariants, re-run the plan's verify command until green, and commit the fix
(Co-Authored-By trailer). Update $D/02-NN-SUMMARY.md.

Return:
## FIX RESULT
plan: 02-NN
status: fixed | still_failing
verify: green | red
root_cause: <one line>
remaining: [<what's still broken, if still_failing>]
```

**Escalation:** if a fixer returns `still_failing` **twice** for the same plan, STOP the harness and
report to the user with the root-cause notes and the failing verify output. Do not loop indefinitely.
Also stop and ask the user if a fix would require a new dependency, a change to a LOCKED decision
(D2-01..D2-22), or writing to a source drive.

---

## 7. Phase verification + stop (after Wave 6 is green)

1. Run the full suite: `uv run pytest` (unit+integration+chaos). The `benchmark`/`hardware`-marked
   scale + concurrency gates (NFR-4 <30 s, NFR-13 ≤1.3×) run explicitly per 02-15; run them if the
   environment permits, else record as human-checks.
2. **Goal-backward phase verification** against the 5 ROADMAP Phase-2 / SPEC §15 success criteria.
   Either spawn `subagent_type: "gsd-verifier"` for Phase 2, or run `/gsd-verify-work` — produce
   `$D/02-VERIFICATION.md` with `status: passed | human_needed | gaps_found`.
   - `passed` → continue to step 3.
   - `gaps_found` → dispatch fixer(s) for the gaps (one closure attempt), re-verify. If still gaps,
     report to the user.
   - `human_needed` → collect the deferred items (real ≥3-drive concurrency, `preflight-dest` on the
     real external APFS SSD, sensitive recall on a real wallet/key corpus — these were planned as
     `<human-check>` items in 02-07/02-08/02-15) into `$D/02-HUMAN-UAT.md` and present them to the user.
3. **Record state (do NOT run milestone lifecycle):**
   ```
   node "$GSD" state record-session --stopped-at "Phase 2 executed + verified (M1)" \
     --resume-file "$D/02-VERIFICATION.md"
   ```
   Update ROADMAP Phase-2 progress if a handler exists; commit STATE/ROADMAP.
4. **STOP.** Print a summary: waves run, plans completed, fixers dispatched, verification status, and
   the human-check list. Per `--to phase 2`, do NOT audit/complete/cleanup the milestone and do NOT
   start Phase 3. Tell the user how to resume the milestone (`/gsd-autonomous --from 3` or
   `/gsd-execute-phase` for any remaining gaps).

---

## 8. Quick controller checklist

- [ ] Wave 1 green (02-01, 02-02) — schema migration applies, `SCHEMA_VERSION==2`, TOML packs load, verbs registered
- [ ] Wave 2 green (02-03..02-08) — serialization enforced (07↔08, __init__ order); sensitive recall test green
- [ ] Wave 3 green (02-09, 02-10, 02-11, 02-14) — CAS kill-9 chaos green, migration 003 applies, snapshot integrity green
- [ ] Wave 4 green (02-12) — `capture` single-read tee via `finalize_published_temp`; `scan` unchanged
- [ ] Wave 5 green (02-13) — ingest tally-from-committed-truth; snapshot auto-fires on drive→ingested
- [ ] Wave 6 green (02-15) — scale/concurrency gates + M1 gate e2e
- [ ] Full suite green; 02-VERIFICATION.md written
- [ ] Human-check items collected; STATE recorded; **STOPPED** (no lifecycle, no Phase 3)
```
```
