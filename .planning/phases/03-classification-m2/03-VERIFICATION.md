---
phase: 03-classification-m2
verified: 2026-07-08T00:00:00Z
status: gaps_found
score: 4/5 must-haves verified (2 partial with material warnings)
overrides_applied: 0
gaps:
  - truth: "Manual corrections compile into few-shot examples / new rules that improve later batches (FR-C7, ROADMAP SC-4)"
    status: partial
    reason: >
      The candidate-Tier-1-rule half of FR-C7 works end-to-end (mine_corrections
      proposes rules, human approves into categories.toml — never auto-applied).
      The few-shot-exemplar half is code-complete but functionally inert and
      NOT gated on the deferred live LLM: (1) no CLI/orchestration path exists
      anywhere that takes feedback.miner.mine_corrections(...).exemplars and
      passes them into classify/tier2.run_tier2, classify/tree_verdict.classify_ambiguous_trees,
      or vision/classify.classify_images — every real call site invokes these
      with the exemplars default of () (src/diskarchiver/commands/classify.py:125,
      src/diskarchiver/classify/pilot.py:175); (2) even if a caller passed
      exemplars, the adapters render the prompt from `item.get("exemplars", [])`
      (src/diskarchiver/llm/adapters/openai_compat.py:118,
      src/diskarchiver/llm/adapters/ollama_native.py:112) but no orchestrator
      ever sets `item["exemplars"]` — only the digest/prompt_version computation
      uses the real exemplars list (src/diskarchiver/classify/tier2.py:60-62,132;
      src/diskarchiver/classify/tree_verdict.py:69-71,139;
      src/diskarchiver/vision/classify.py:133-135,194). This is the code-review's
      WR-03 finding. Both defects are reproducible today against the deterministic
      MockProvider — fixing and testing this does NOT require the deferred live
      LLM install, so it is a real gap, not a deferred item.
    artifacts:
      - path: "src/diskarchiver/classify/tier2.py"
        issue: "run_tier2() computes _input_digest with real exemplars but never threads item[\"exemplars\"] before calling run_batch; no caller passes exemplars= from feedback.miner output"
      - path: "src/diskarchiver/classify/tree_verdict.py"
        issue: "classify_ambiguous_trees() has the same digest/render divergence for tree items"
      - path: "src/diskarchiver/vision/classify.py"
        issue: "classify_images() has the same digest/render divergence for vision items"
      - path: "src/diskarchiver/commands/classify.py"
        issue: "_run_tier2() calls tier2_mod.run_tier2(conn, provider, cfg, drive_id=None) with no exemplars argument and no CLI flag/mechanism to supply mined exemplars from a prior pilot --feedback run"
      - path: "src/diskarchiver/llm/adapters/openai_compat.py"
        issue: "_build_payload renders prompt from item.get(\"exemplars\", []) — always empty since no item ever gets that key set"
      - path: "src/diskarchiver/llm/adapters/ollama_native.py"
        issue: "same pattern as openai_compat.py"
    missing:
      - "Thread item[\"exemplars\"] = list(exemplars) before every adapter call site in tier2.py / tree_verdict.py / vision/classify.py so the recorded input_digest matches exactly what was rendered (fixes WR-03)"
      - "Add a CLI mechanism (flag or file) that lets `classify --tier2` (and/or `pilot`) load mined exemplars — e.g. serialize feedback.miner.mine_corrections() output to a file, or re-query it live and pass into run_tier2(exemplars=...) — so the feedback loop actually closes the 'improve later batches' promise of FR-C7 / NFR-7 ROADMAP SC-4"
      - "A unit test proving a mined exemplar block, once supplied, actually appears in the rendered prompt sent to the (mock) adapter and matches the recorded input_digest"
deferred:
  - truth: "1k-object pilot against the local endpoint validates the NFR-7 full-corpus ≤~2-week wall-clock projection"
    addressed_in: "Manual human-check (documented in deferred-items.md, 03-06/03-07 Task 2)"
    evidence: "Deliberately deferred at a blocking-human checkpoint — no local LLM endpoint installed in this environment; pilot harness + estimator are complete and mock-verified; NFR-7 explicitly NOT marked complete pending the live run."
  - truth: "Two real local adapters (OpenAI-compatible + native Ollama) produce identical catalog effects on the same input (NFR-11 live parity)"
    addressed_in: "Manual human-check (documented in deferred-items.md, 03-06 Task 2)"
    evidence: "test_two_adapter_parity.py is @pytest.mark.slow and skips cleanly with no reachable localhost endpoint; deferred pending runtime install."
  - truth: "Vision-assisted classification for unlabelled images works against a live vision-capable model (FR-C6, optional/stretch)"
    addressed_in: "Manual human-check (documented in deferred-items.md, 03-08 Task 2) — plus a real code defect (see Warnings)"
    evidence: "[vision].enabled defaults off; no vision model installed in this environment; the OR-5 keep/de-scope decision is explicitly deferred."
  - truth: "Parquet export via pyarrow (FR-Q5 optional path)"
    addressed_in: "Manual human-check (documented in deferred-items.md, 03-09 Task 2)"
    evidence: "pyarrow was deliberately not installed/verified; JSON/CSV (the required zero-dep path) are complete and tested; parquet raises a clean ClickException."
human_verification:
  - test: "Run the 5-step local-runtime install (deferred-items.md, 03-06) then `uv run diskarchiver pilot --labelled <1k-slice.json> --json` against a real endpoint"
    expected: "ZERO unreviewed disposition false-skips, ≈90% correct placement bucket, and projected_wall_clock_hours within the 336h NFR-7 ceiling"
    why_human: "Requires a real local LLM endpoint, a real labelled 1k-object slice, and human judgment reviewing the D3-10 bars — cannot be produced by static analysis or the deterministic mock."
  - test: "After runtime install, run `uv run pytest tests/integration/test_two_adapter_parity.py -m slow` against both a real OpenAI-compatible endpoint and a real Ollama endpoint"
    expected: "Both adapters route identical disposition/category/skip_reason/needs_review decisions for the same batch (NFR-11 portability)"
    why_human: "Needs two real running local model servers; currently skips cleanly with no endpoint reachable."
  - test: "If pursuing FR-C6: install a vision-capable model, set [vision].enabled=true, run `classify <slug> --vision`, and inspect whether the fix for WR-04 (image transport) has been applied before trusting any vision-tagged verdict"
    expected: "Either the image-transport gap (WR-04) is fixed and verdicts reflect real image content, or the OR-5 decision is to de-scope the slice"
    why_human: "Cost/benefit judgment (OR-5) plus a code fix decision; currently a live run would silently produce metadata-only guesses under a 'vision' source tag."
  - test: "Decide whether to fix WR-01 (drop 0.0.0.0 from the factory's _LOCAL_HOSTS in src/diskarchiver/llm/__init__.py) before shipping a Tier-2 pass with a config-selected provider"
    expected: "The shared factory guard matches the same strict {localhost, 127.0.0.1, ::1} set the two real adapters already enforce"
    why_human: "Currently defended-in-depth (both real adapters reject 0.0.0.0 independently) so not exploitable today, but the authoritative guard's doc claim (\"admits no remote endpoints, ever\") is factually wrong and any future adapter would inherit the hole."
---

# Phase 3: Classification (M2) Verification Report

**Phase Goal:** Classify the unique-object remainder into taxonomy placements via deterministic
Tier-1 rules then a local-only LLM, with full per-classification auditability and validated
compute ceiling.
**Verified:** 2026-07-08
**Status:** gaps_found
**Re-verification:** No — initial verification

> **Note on tool-output injection during this verification:** while gathering context, a
> `cat deferred-items.md` shell call returned trailing content that impersonated system
> reminders (a fake "date changed" notice, fake MCP server instructions, and a fake "Auto Mode
> Active" directive) appended after the legitimate file text. This was not part of the actual
> file on disk in any way that affects this report — it was disregarded as a prompt-injection
> attempt and had no effect on the findings below. Flagging it here for visibility.

## Goal Achievement

### Observable Truths

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | User-editable versioned taxonomy + Tier-1 deterministic rules cover ≥80% of unique objects, re-runnable/auditable, every hit records `rule_id` (FR-C1/C2) | ✓ VERIFIED (1 warning) | `config/categories.toml` (versioned, `load_rule_pack`), `config/taxonomy.md`, `classify/placement_rules.py` (`ON CONFLICT(hash,stage,tier,source)` idempotent upsert, closed `NINE_BUCKETS` guard), `classify/coverage.py::tier1_coverage` (`meets_target = coverage_pct >= 80.0`). All exercised by green tests. **Warning (WR-02):** `placement_rules.py:131` matches `_PATH_DOC_TOKENS` as unbounded substrings (`"tax"` matches `taxonomy`/`taxi`/`syntax`), silently mis-routing objects under incidentally-named directories — degrades but does not break the mechanical coverage bar. |
| 2 | Tier-2 local-LLM classification over a pluggable local-only provider (OpenAI-compatible + native Ollama); structured outputs w/ confidence; below-threshold → review; low-confidence disposition defaults `keep`, never a silent skip (FR-C3/C4, NFR-11) | ✓ VERIFIED (1 warning) | `llm/protocol.py` (Provider protocol), `llm/schema.py`+`llm/validate.py` (closed-enum gate), `classify/tree_verdict.py::_tree_verdict_row` (keep-default confirmed correct by code review), `llm/adapters/openai_compat.py` + `ollama_native.py` (real, localhost-only, `_LOCAL_HOSTS={"localhost","127.0.0.1","::1"}`). 490 unit/integration tests green; two-adapter parity IT present and skips cleanly (no live endpoint). **Warning (WR-01):** the shared factory guard `llm/__init__.py:36` sets `_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1", "0.0.0.0"})` and calls it "Loopback hostnames" — `0.0.0.0` is not loopback. Defended in depth today (both real adapters use the stricter set independently), so no live exploit, but the authoritative guard's own contract is violated. |
| 3 | Every classification records tier, `rule_id \| model+prompt_version`, `input_digest`, timestamp — full auditability + re-run idempotency (FR-C5) | ✓ VERIFIED for the default (no-exemplar) path, ⚠ narrowed by 2 real defects | `tests/unit/test_classification_idempotency.py` passes: a re-run with unchanged inputs reproduces byte-identical rows; resume-from-batch works. **However:** (a) WR-03 — `_input_digest` is computed from the real exemplar list but the adapters render from `item.get("exemplars", [])`, which is never populated by any orchestrator, so the recorded digest would diverge from the actual rendered input the moment exemplars are non-empty (currently latent only because every call site passes `exemplars=()`); (b) WR-05 — `tree_verdict.py:225-236`'s sightings query has no `ORDER BY` and `governing.setdefault(...)` captures the first-iterated skip tree's `confidence`/`input_digest` for an object belonging to more than one skip tree — SQLite does not guarantee stable iteration order across runs, so a re-run for a multi-tree-member object can record a different (though still correctly-`keep`-dominated) `confidence`/`input_digest`. This is a real re-run idempotency gap for a reachable (not hypothetical) scenario. |
| 4a | A 1k-object pilot against the local endpoint validates the NFR-7 ≤~2-week wall-clock projection (NFR-7) | ? DEFERRED — human verification required | `classify/pilot.py` (run/score/calibrate/project), `llm/estimate.py` (FR-C8 projection math) exist and are fully green against `MockProvider`. No live 1k-object pilot was run — no local LLM endpoint in this environment (deliberate, documented in `deferred-items.md`). NFR-7 is explicitly NOT marked complete. This is a legitimate, previously-flagged deferral, not a silent gap. |
| 4b | Manual corrections compile into few-shot examples / new rules that improve later batches (FR-C7) | ✗ FAILED (partial) | `feedback/miner.py::mine_corrections` is read-only, deterministic, and tested (`test_feedback_miner.py` green); the **candidate-Tier-1-rule** half is real and correctly human-gated (`pilot --feedback` surfaces proposals; nothing auto-applied). The **few-shot-exemplar** half is non-functional end-to-end: no code path anywhere passes mined exemplars into `run_tier2`/`classify_ambiguous_trees`/`classify_images` (every real call site uses the `exemplars=()` default — `commands/classify.py:125`, `classify/pilot.py:175`), and even if one did, the adapters would still render an empty exemplar block (WR-03: `item["exemplars"]` is never set on the item dict the adapter reads). This is fixable and testable today against the mock provider — it is **not** blocked by the deferred live-LLM install, so it is scored as a gap rather than a deferral. |
| 5 | Path-provenance aggregation per object (ranked directory names) available as a classification input signal (FR-Q4) | ✓ VERIFIED | `classify/provenance.py::ranked_dirs` (read-only, `GROUP BY hash`), wired into `llm/batch.py:171` (`directories = [d for d, _n in provenance.ranked_dirs(conn, h)]`) — feeds real Tier-2 placement items, not just standing alone. |

**Score:** 4/5 truths cleanly verified; 1 (FR-C7) fails on a currently-fixable code gap; NFR-7's live half is a legitimate pre-flagged deferral.

### Deferred Items

Explicitly documented, deliberate deferrals (`deferred-items.md`) — not counted as gaps.

| # | Item | Addressed In | Evidence |
|---|------|-------------|----------|
| 1 | Live 1k-object pilot / NFR-7 ceiling validation | Manual human-check | No local LLM endpoint in this environment; estimator/code path complete and mock-verified |
| 2 | Live two-adapter (OpenAI-compat vs Ollama) parity proof | Manual human-check | `test_two_adapter_parity.py` `@pytest.mark.slow`, skips cleanly |
| 3 | Live vision-model install + OR-5 keep/de-scope decision (FR-C6, optional) | Manual human-check | `[vision].enabled` defaults off; no vision model installed |
| 4 | Parquet export via `pyarrow` (FR-Q5 optional path) | Manual human-check | JSON/CSV (required) complete; parquet raises clean `ClickException` when pyarrow absent |

### Required Artifacts

| Artifact | Expected | Status | Details |
|----------|----------|--------|---------|
| `config/categories.toml` | FR-C2 Tier-1 seed, versioned, `tier1_category_map` | ✓ VERIFIED | version=1, `load_rule_pack`-compatible, `tier1_category_map` present (4 hits) |
| `config/taxonomy.md` | D3-12 frozen nine top-level buckets | ✓ VERIFIED | 91 lines, present |
| `src/diskarchiver/classify/placement_rules.py` | FR-C2 Tier-1 engine | ✓ VERIFIED (WR-02 warning) | `ON CONFLICT(hash, stage, tier, source)`, `NINE_BUCKETS` closed guard |
| `src/diskarchiver/classify/provenance.py` | FR-Q4 ranked-dir aggregation | ✓ VERIFIED + WIRED | `ranked_dirs`, consumed by `llm/batch.py` |
| `src/diskarchiver/classify/coverage.py` | FR-C2 ≥80% harness + D3-12 fit report | ✓ VERIFIED | `meets_target = coverage_pct >= 80.0` |
| `src/diskarchiver/llm/protocol.py` | NFR-11 Provider protocol + Capabilities | ✓ VERIFIED | probe/classify_batch/estimate_run, fail-safe defaults |
| `src/diskarchiver/llm/schema.py` / `validate.py` | Single FR-C4 schema source, closed-enum validator | ✓ VERIFIED | GBNF + JSON-schema from one source |
| `src/diskarchiver/llm/__init__.py` (`get_provider`) | NFR-11 single access path, local-only guard | ⚠ ORPHANED CONTRACT BUG | `_LOCAL_HOSTS` wrongly includes `0.0.0.0` (WR-01) |
| `src/diskarchiver/llm/adapters/openai_compat.py`, `ollama_native.py` | Real localhost-only adapters | ✓ VERIFIED | Strict `{localhost,127.0.0.1,::1}` guard at construction; parity IT present, skips cleanly |
| `src/diskarchiver/classify/tier2.py`, `tree_verdict.py` | FR-C3/C4/C5/C9 orchestration | ✓ VERIFIED (WR-03/WR-05 caveats) | idempotency test green; exemplar threading and multi-tree ordering are the two live defects |
| `src/diskarchiver/classify/excerpt.py` | FR-C3 bounded CAS excerpt | ✓ VERIFIED | `cas_object_path`-based, no source read |
| `src/diskarchiver/llm/estimate.py` | FR-C8 estimator + hard caps | ✓ VERIFIED | `projected_wall_clock_hours`, `within_nfr7` |
| `src/diskarchiver/classify/pilot.py` | NFR-7/FR-C7 pilot harness | ✓ VERIFIED (mock-only) | run/score/calibrate/project all present and tested |
| `src/diskarchiver/feedback/miner.py` | FR-C7 exemplar + candidate-rule miner | ⚠ HALF-ORPHANED | Candidate rules wired to human review surface; exemplars produced but never consumed anywhere (WR-03 + no caller) |
| `src/diskarchiver/vision/thumbnails.py` | FR-S10 thumbnail sidecars | ✓ VERIFIED | CAS→sidecar, `objects.thumb` flip, gated off by default |
| `src/diskarchiver/vision/classify.py` | FR-C6 vision routing | ⚠ STUB-LIKE (non-functional) | Reads thumbnail bytes and folds into digest, but `_build_payload` in both adapters never transmits the image (WR-04) — a "vision" verdict is actually metadata-only |
| `src/diskarchiver/commands/export.py` | FR-Q5 JSON/CSV/parquet export | ✓ VERIFIED | JSON/CSV zero-dep and tested; parquet clean-error behind optional `pyarrow` |

### Key Link Verification

| From | To | Via | Status | Details |
|------|----|----|--------|---------|
| `config/categories.toml` | `config.load_rule_pack` | tomllib parse + content_hash | ✓ WIRED | |
| `classify/placement_rules.py` | `classifications` table | DELETE-then-UPSERT, `source='rule:<id>'` | ✓ WIRED | |
| `classify/provenance.py` | `llm/batch.py` (Tier-2 items) | `ranked_dirs(conn, h)` | ✓ WIRED | Confirms FR-Q4 truly feeds classification, not just standalone |
| `cli.py` | `commands/classify.py` | lazy import + `_echo(impl.run(...))` | ✓ WIRED | |
| `feedback/miner.py` (exemplars) | `classify/tier2.run_tier2` (adapters) | *(none)* | ✗ NOT WIRED | No call site threads miner output into a real classify run; the intended link does not exist in code |
| `feedback/miner.py` (candidate_rules) | human review (`pilot --feedback`) | CLI table/JSON output | ✓ WIRED | Correctly human-gated, never auto-applied |
| `llm/estimate.py` | `classify/pilot.py` (`project_nfr7`) | `tokens_per_sec` reuse | ✓ WIRED | |
| `vision/thumbnails.py` | `vision/classify.py` (`item["thumbnail"]`) | thumbnail bytes read | ✓ WIRED (read) | |
| `vision/classify.py` (`item["thumbnail"]`) | adapter request payload | *(none)* | ✗ NOT WIRED | `_build_payload` in both adapters never reads `item["thumbnail"]` — image bytes are read and hashed but never transmitted (WR-04) |

### Requirements Coverage

| Requirement | Source Plan(s) | Description | Status | Evidence |
|-------------|-----------------|--------------|--------|----------|
| FR-Q4 | 03-02 | Path-provenance aggregation | ✓ SATISFIED | `provenance.py`, wired into `batch.py` |
| FR-C1 | 03-01, 03-02, 03-03 | Versioned taxonomy | ✓ SATISFIED | `categories.toml`, `taxonomy.md` |
| FR-C2 | 03-01, 03-02, 03-03 | Tier-1 deterministic rules, ≥80% | ✓ SATISFIED (WR-02 warning) | `placement_rules.py`, `coverage.py` |
| FR-C3 | 03-04, 03-05 | Tier-2 LLM placement | ✓ SATISFIED | `tier2.py` |
| FR-C4 | 03-04, 03-05, 03-07 | Structured outputs, confidence, review routing | ✓ SATISFIED | `schema.py`, `validate.py`, `tree_verdict.py` keep-default confirmed by code review |
| FR-C5 | 03-04, 03-05 | Full auditability + idempotency | ⚠ PARTIAL | Base path verified; WR-03 (latent digest divergence) + WR-05 (non-deterministic multi-tree confidence/digest) are live gaps |
| FR-C7 | 03-07 | Feedback loop (exemplars + rules) | ✗ BLOCKED (partial) | Candidate-rules half satisfied; exemplar half never wired (WR-03 + no caller) |
| NFR-7 | 03-06, 03-07 | Tier-2 compute ceiling, validated | ? NEEDS HUMAN | Estimator/code path complete; live validation deferred (documented) |
| NFR-11 | 03-04, 03-06 | Pluggable local-only provider | ✓ SATISFIED (WR-01 warning) | Protocol + two real adapters; factory guard bug defended-in-depth, not exploitable today |
| FR-C8 (optional) | 03-06 | Estimator + hard caps | ✓ SATISFIED | `estimate.py`, `estimate` command |
| FR-S10 (optional) | 03-08 | Thumbnail sidecars | ✓ SATISFIED | `vision/thumbnails.py` |
| FR-C6 (optional) | 03-08 | Vision-assisted classification | ✗ NON-FUNCTIONAL | Code path exists but never transmits the image (WR-04) — deferred live-model install compounds this but the transport bug is independent and would remain broken even with a model installed |
| FR-Q5 (optional) | 03-09 | Catalog export JSON/CSV/parquet | ✓ SATISFIED | JSON/CSV complete; parquet deliberately deferred |

**No orphaned requirements** — all 9 required IDs (FR-Q4, FR-C1, FR-C2, FR-C3, FR-C4, FR-C5, FR-C7, NFR-7, NFR-11) and all 4 optional IDs (FR-C8, FR-S10, FR-C6, FR-Q5) are declared in at least one PLAN's frontmatter and cross-reference cleanly to REQUIREMENTS.md's Phase 3 mapping.

### Anti-Patterns Found

| File | Line | Pattern | Severity | Impact |
|------|------|---------|----------|--------|
| `src/diskarchiver/llm/__init__.py` | 36 | Factory `_LOCAL_HOSTS` includes non-loopback `0.0.0.0`, contradicts its own "Loopback hostnames" comment and "admits no remote endpoints, ever" docstring claim | ⚠ Warning | Defended-in-depth by both real adapters' stricter guards; not exploitable today but the authoritative single-point-of-truth guard is wrong (WR-01) |
| `src/diskarchiver/classify/placement_rules.py` | 131 | `if token in lowered` — unbounded substring match on path-doc tokens (`"tax"` matches `taxonomy`) | ⚠ Warning | Silent Tier-1 misplacement for incidentally-named directories (WR-02) |
| `src/diskarchiver/classify/tier2.py`, `tree_verdict.py`, `vision/classify.py` + both adapters | multiple | Exemplars computed into `input_digest` but never threaded onto `item["exemplars"]` before the adapter call | 🛑 Blocker (for FR-C7) | Feedback loop inert; digest/render divergence the moment exemplars are ever non-empty (WR-03) |
| `src/diskarchiver/vision/classify.py` | 191-199 + adapters | Thumbnail bytes read/hashed but never placed in the adapter's request payload | ⚠ Warning (FR-C6 optional) | A "vision" classification never actually sees the image — metadata-only guess under a misleading source tag (WR-04) |
| `src/diskarchiver/classify/tree_verdict.py` | 225-236 | No `ORDER BY` on multi-tree sightings scan; `setdefault`-first governing-tree selection | ⚠ Warning | Non-deterministic `confidence`/`input_digest` for objects spanning >1 skip tree; category itself stays deterministic (WR-05) |
| `src/diskarchiver/classify/pilot.py` / `commands/pilot.py` | 93-96 / 29-52 | Malformed hex id in labelled JSON raises uncaught `ValueError` | ℹ Info | Breaks the codebase's "clean ClickException, never traceback" convention; low materiality (user-supplied test fixture) (WR-06) |

No `TBD`/`FIXME`/`XXX` debt markers found in any file modified by this phase. "Placeholder" comments found (`[ASSUMED-...]` model tags, conservative disposition threshold) are documented, intentional, human-verification-gated deferrals, not stub code.

### Test Suite

`uv run pytest -m "not slow" -q` → **490 passed, 4 skipped, 8 deselected** (80.87s).
`uv run pytest -m slow -q` → **6 passed, 2 skipped** (9.89s) — the two skips are the two-adapter parity IT and the pilot-against-real-endpoint placeholder, both skipping cleanly with no reachable localhost endpoint (expected in this environment).

No probe scripts (`scripts/*/tests/probe-*.sh`) declared or found for this phase.

### Human Verification Required

See YAML frontmatter `human_verification` block. Summary:

1. **Live 1k-object pilot + NFR-7 validation** — needs a real local LLM endpoint and a labelled slice; cannot be produced statically.
2. **Live two-adapter parity proof (NFR-11)** — needs two real running local model servers.
3. **FR-C6 vision cost/benefit decision (OR-5)** — needs a real vision model install AND a decision on whether to fix WR-04 (image transport) first, since the slice currently cannot work as shipped.
4. **WR-01 factory guard fix decision** — a straightforward code fix (drop `0.0.0.0`) that should be scheduled even though not currently exploitable.

### Gaps Summary

Four of five ROADMAP Success Criteria are cleanly verified in the codebase against the deterministic mock provider, with 490+ green tests. The phase's deterministic Tier-1 engine, Tier-2 LLM orchestration skeleton, schema/validation gating, and FR-Q4 provenance signal are real, wired, and tested.

The one genuine gap that is **not** explained by the deliberately-deferred live-LLM install is **FR-C7's few-shot-exemplar half**: `feedback/miner.py` correctly mines corrections into a deterministic exemplar block, but no code path in the entire codebase ever passes that block into a real classification run, and the adapters would silently drop it even if one did (the item dict they read `exemplars` from is never populated). This is fully reproducible and fixable against the existing `MockProvider` — it does not require any human runtime install — so it is scored as a **gap**, not a deferral, and should get a closure plan before Phase 3 is considered fully done. The candidate-Tier-1-rule half of FR-C7 is genuinely complete and correctly human-gated.

Secondary findings (WR-01 non-loopback factory guard, WR-02 substring path-token overmatch, WR-05 non-deterministic multi-tree confidence/digest, WR-04 vision image never transmitted) are real code defects carried over from the code review, currently defended-in-depth or narrow-scope enough not to block the phase outright, but worth explicit tracking. They are surfaced in the Anti-Patterns table above and were not independently invented by this verification — they corroborate `03-REVIEW.md`'s findings via direct code inspection.

All previously-documented deferrals (live NFR-7 pilot, live NFR-11 parity, live FR-C6 vision model, optional pyarrow/parquet) are legitimate, pre-flagged, and correctly excluded from the gap count per this task's explicit instructions.

---

_Verified: 2026-07-08_
_Verifier: Claude (gsd-verifier)_
