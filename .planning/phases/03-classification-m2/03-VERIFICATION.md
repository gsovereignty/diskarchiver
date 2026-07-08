---
phase: 03-classification-m2
verified: 2026-07-08T12:00:00Z
status: human_needed
score: 5/5 must-haves verified (all required truths code-complete; NFR-7's live pilot half remains a pre-flagged human step)
overrides_applied: 0
re_verification:
  previous_status: gaps_found
  previous_score: 4/5 (FR-C7 failed; WR-01/WR-02/WR-05 warnings on otherwise-verified truths)
  gaps_closed:
    - "FR-C7 few-shot exemplar half: item[\"exemplars\"] is now threaded onto every batch item in tier2._run_placement, tree_verdict.classify_ambiguous_trees, and vision.classify_images BEFORE the provider call — digest/render divergence (WR-03) closed; a real CLI path (`classify <slug> --tier2 --feedback`) sources mined exemplars from feedback.miner.mine_corrections and injects them (commit 8b389fc, tests/unit/test_exemplar_wiring.py)."
    - "WR-01: 0.0.0.0 removed from llm/__init__.py's _LOCAL_HOSTS — the authoritative factory guard now matches the two real adapters' strict {localhost, 127.0.0.1, ::1} set (commit 9fe9069, test_get_provider_rejects_wildcard_0_0_0_0)."
    - "WR-02: placement_rules.py path-token matching is now whole-path-segment, not unbounded substring — 'tax' no longer matches 'taxonomy'/'syntax'; plural 'invoices' explicitly enumerated to preserve the existing legitimate route (commit bfcd68a, test_path_token_matches_whole_segment_not_substring)."
    - "WR-05: tree_verdict.propagate now scans multi-tree sightings with ORDER BY hash, tree_instance_id and selects the deterministic lowest-governing-tree id, closing the FR-C5 re-run non-determinism for objects belonging to >1 skip tree (commit ff7fd31, test_multi_tree_member_confidence_is_deterministic)."
  gaps_remaining: []
  regressions: []
deferred:
  - truth: "1k-object pilot against the local endpoint validates the NFR-7 full-corpus <=~2-week wall-clock projection"
    addressed_in: "Manual human-check (deferred-items.md, 03-06/03-07 Task 2) — unchanged by this gap-closure pass"
    evidence: "No local LLM endpoint installed in this environment; pilot harness + estimator are complete and mock-verified; NFR-7 explicitly not marked complete pending the live run."
  - truth: "Two real local adapters (OpenAI-compatible + native Ollama) produce identical catalog effects on the same input (NFR-11 live parity)"
    addressed_in: "Manual human-check (deferred-items.md, 03-06 Task 2) — unchanged"
    evidence: "test_two_adapter_parity.py is @pytest.mark.slow and skips cleanly with no reachable localhost endpoint."
  - truth: "Vision-assisted classification for unlabelled images works against a live vision-capable model, AND the image-transport gap (WR-04) is fixed (FR-C6, optional/stretch)"
    addressed_in: "Manual human-check (deferred-items.md, 03-08 Task 2) — WR-04 explicitly LEFT OUT of this gap-closure pass by instruction"
    evidence: "[vision].enabled defaults off; no vision model installed; vision/classify.py's _build_payload transport gap (image bytes never sent) is untouched and documented as an independent, still-open optional-stretch defect."
  - truth: "Parquet export via pyarrow (FR-Q5 optional path)"
    addressed_in: "Manual human-check (deferred-items.md, 03-09 Task 2) — unchanged"
    evidence: "pyarrow deliberately not installed/verified; JSON/CSV (required zero-dep path) complete and tested."
human_verification:
  - test: "Run the 5-step local-runtime install (deferred-items.md, 03-06) then `uv run diskarchiver pilot --labelled <1k-slice.json> --json` against a real endpoint"
    expected: "ZERO unreviewed disposition false-skips, ~90% correct placement bucket, and projected_wall_clock_hours within the 336h NFR-7 ceiling"
    why_human: "Requires a real local LLM endpoint, a real labelled 1k-object slice, and human judgment reviewing the D3-10 bars — cannot be produced by static analysis or the deterministic mock."
  - test: "After runtime install, run `uv run pytest tests/integration/test_two_adapter_parity.py -m slow` against both a real OpenAI-compatible endpoint and a real Ollama endpoint"
    expected: "Both adapters route identical disposition/category/skip_reason/needs_review decisions for the same batch (NFR-11 portability)"
    why_human: "Needs two real running local model servers; currently skips cleanly with no endpoint reachable."
  - test: "If pursuing FR-C6: fix WR-04 (image transport — thumbnail bytes are read but never placed in the adapter's request payload) BEFORE installing a vision-capable model and trusting any vision-tagged verdict"
    expected: "Either WR-04 is fixed and a live vision run reflects real image content, or the OR-5 decision is to de-scope the slice"
    why_human: "Cost/benefit judgment (OR-5) plus a code-fix decision that was explicitly out of scope for this gap-closure pass; currently a live run would silently produce metadata-only guesses under a 'vision' source tag."
---

# Phase 3: Classification (M2) Verification Report — Re-Verification

**Phase Goal:** Classify the unique-object remainder into taxonomy placements via deterministic
Tier-1 rules then a local-only LLM, with full per-classification auditability and validated
compute ceiling.
**Verified:** 2026-07-08
**Status:** human_needed
**Re-verification:** Yes — after gap closure (previous verdict: `gaps_found`, 2026-07-08)

## Summary of Change Since Prior Verification

The prior verification (`gaps_found`) identified one genuine, fixable code gap (FR-C7's
few-shot-exemplar half, WR-03) and three warnings on otherwise-verified truths (WR-01, WR-02,
WR-05). All four were fixed in four atomic commits (`9fe9069`, `bfcd68a`, `ff7fd31`, `8b389fc`)
documented in `03-GAPFIX-SUMMARY.md`. This re-verification re-read every changed file directly
(not the SUMMARY's prose) and re-ran the full non-slow test suite.

**Verdict: all four gaps are genuinely closed in the codebase, not just claimed.** No regressions
were introduced. The remaining open items are the same four deliberately-deferred live-endpoint
verifications already documented in `deferred-items.md` before this pass — they are unaffected by
(and out of scope for) this gap-closure round, per explicit instruction (WR-04/vision transport
was intentionally left untouched).

## Goal Achievement

### Observable Truths (Updated)

| # | Truth | Prior Status | Current Status | Evidence |
|---|-------|--------------|-----------------|----------|
| 1 | User-editable versioned taxonomy + Tier-1 deterministic rules cover >=80% of unique objects, re-runnable/auditable, every hit records `rule_id` (FR-C1/C2) | VERIFIED (1 warning: WR-02) | ✓ VERIFIED — warning closed | `placement_rules.py:139-166` (`classify_object`) now splits `parent_dirs` into path components and matches `_PATH_DOC_TOKENS` against whole segments (`if token in components`), not substrings. `test_path_token_matches_whole_segment_not_substring` proves `taxonomy`/`syntax`/`paralegal` no longer false-match while real segment hits (`tax`, `records/2023/tax`) still place. Plural `invoices` explicitly enumerated in `_PATH_DOC_TOKENS` alongside `invoice` to preserve the m1 fixture's legitimate route. |
| 2 | Tier-2 local-LLM classification over a pluggable local-only provider; structured outputs w/ confidence; below-threshold -> review; low-confidence disposition defaults `keep`, never a silent skip (FR-C3/C4, NFR-11) | VERIFIED (1 warning: WR-01) | ✓ VERIFIED — warning closed | `llm/__init__.py:39` — `_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})`, `0.0.0.0` removed. `test_get_provider_rejects_wildcard_0_0_0_0` asserts the wildcard is absent and rejected via both `base_url` and `host` config forms, for both `openai_compat` and `ollama` provider names. The factory guard now matches the two real adapters' independently-stricter sets exactly — no more contradiction between the guard's docstring ("admits no remote endpoints, ever") and its actual set. |
| 3 | Every classification records tier, `rule_id \| model+prompt_version`, `input_digest`, timestamp — full auditability + re-run idempotency (FR-C5) | VERIFIED for default path, narrowed by WR-03 + WR-05 | ✓ VERIFIED — both live defects closed | **WR-03 (digest/render divergence):** `tier2.py::_run_placement` line 136, `tree_verdict.py::classify_ambiguous_trees` line 143, `vision/classify.py::classify_images` line 198 all now set `item["exemplars"] = list(exemplars)` immediately before computing `_input_digest`/calling `run_batch` — both real adapters (`openai_compat.py:118`, `ollama_native.py:112`) render from that exact same `item.get("exemplars", [])`, so render == digest by construction. `test_mined_exemplars_reach_prompt_and_match_input_digest` and `test_real_adapter_renders_the_threaded_exemplars` prove this against the mock AND against the real `OpenAICompatProvider._build_payload` (no network). **WR-05 (non-deterministic multi-tree confidence/digest):** `tree_verdict.py::propagate` line 235-238 now runs the sightings scan with explicit `ORDER BY hash, tree_instance_id` and lines 246-250 track `governing_tid` to keep only the LOWEST tree_instance_id per hash, deterministically. `test_multi_tree_member_confidence_is_deterministic` seeds an object under two skip trees with distinct confidences (0.91 vs 0.99) and asserts the propagated row always records TreeAlpha's (the lower id's) values, reproducibly. |
| 4a | A 1k-object pilot against the local endpoint validates the NFR-7 <=~2-week wall-clock projection (NFR-7) | DEFERRED — human verification required | ? DEFERRED — unchanged | No live endpoint in this environment; `classify/pilot.py` + `llm/estimate.py` remain fully green against `MockProvider`. Legitimate, pre-flagged, out-of-scope-for-this-pass deferral (unaffected by the gap-closure commits). |
| 4b | Manual corrections compile into few-shot examples / new rules that improve later batches (FR-C7) | ✗ FAILED (partial) | ✓ VERIFIED | Both halves now real and wired: (a) candidate-Tier-1-rule half unchanged, correctly human-gated via `pilot --feedback`; (b) exemplar half: `commands/classify.py::_run_tier2` (lines 133-139) sources `exemplars = miner_mod.mine_corrections(conn).exemplars` when `use_feedback=True` and passes them into `tier2_mod.run_tier2(..., exemplars=exemplars)`; `cli.py` exposes this as `classify <slug> --tier2 --feedback` (lines 320-328); the run event records `"exemplars": len(exemplars)`. Confirmed end-to-end (mined corrections -> rendered prompt -> matching input_digest) by `tests/unit/test_exemplar_wiring.py`, both new tests passing. |
| 5 | Path-provenance aggregation per object (ranked directory names) available as a classification input signal (FR-Q4) | ✓ VERIFIED | ✓ VERIFIED — unchanged | `classify/provenance.py::ranked_dirs`, wired into `llm/batch.py:171`. No change in this pass; re-confirmed still wired and unaffected by the gap-closure commits. |

**Score:** 5/5 required truths now cleanly verified in code (up from 4/5). NFR-7's live-pilot half remains a legitimate, unaffected, pre-flagged human-verification deferral — not a gap.

### Deferred Items (Unchanged by This Pass)

| # | Item | Addressed In | Evidence |
|---|------|-------------|----------|
| 1 | Live 1k-object pilot / NFR-7 ceiling validation | Manual human-check | No local LLM endpoint in this environment; estimator/code path complete and mock-verified |
| 2 | Live two-adapter (OpenAI-compat vs Ollama) parity proof | Manual human-check | `test_two_adapter_parity.py` `@pytest.mark.slow`, skips cleanly |
| 3 | Live vision-model install + OR-5 keep/de-scope decision + WR-04 image-transport fix (FR-C6, optional) | Manual human-check | `[vision].enabled` defaults off; no vision model installed; WR-04 explicitly out of scope for this gap-closure pass by instruction |
| 4 | Parquet export via `pyarrow` (FR-Q5 optional path) | Manual human-check | JSON/CSV (required) complete; parquet raises clean `ClickException` when pyarrow absent |

### Required Artifacts (Delta Only — Files Touched by Gap Closure)

| Artifact | Prior Status | Current Status | Details |
|----------|--------------|-----------------|---------|
| `src/diskarchiver/llm/__init__.py` | ⚠ ORPHANED CONTRACT BUG (WR-01) | ✓ VERIFIED | `_LOCAL_HOSTS` now `{"localhost", "127.0.0.1", "::1"}`; docstring comment updated to explain the WR-01 fix inline |
| `src/diskarchiver/classify/placement_rules.py` | ✓ VERIFIED (WR-02 warning) | ✓ VERIFIED | Whole-segment token matching (`components` set built from split parent paths); `_PATH_DOC_TOKENS` gains explicit `invoices` plural |
| `src/diskarchiver/classify/tier2.py` | ✓ VERIFIED (WR-03 caveat) | ✓ VERIFIED | `_run_placement` threads `item["exemplars"]` before `_input_digest`/`run_batch` |
| `src/diskarchiver/classify/tree_verdict.py` | ✓ VERIFIED (WR-03/WR-05 caveats) | ✓ VERIFIED | `classify_ambiguous_trees` threads `item["exemplars"]`; `propagate` adds `ORDER BY hash, tree_instance_id` + lowest-governing-tree selection |
| `src/diskarchiver/vision/classify.py` | ⚠ STUB-LIKE (WR-03 caveat + WR-04) | ⚠ STUB-LIKE (WR-04 only) | `classify_images` now threads `item["exemplars"]` (digest/render consistent); WR-04 (image bytes never transmitted to the adapter) is UNCHANGED and remains a known, documented, out-of-scope-for-this-pass defect |
| `src/diskarchiver/feedback/miner.py` | ⚠ HALF-ORPHANED | ✓ WIRED | `mine_corrections(conn).exemplars` is now consumed by `commands/classify.py::_run_tier2` via the new `--feedback` flag |
| `src/diskarchiver/commands/classify.py` | Named as missing-mechanism artifact | ✓ VERIFIED | `_run_tier2(..., use_feedback: bool = False)` sources and threads mined exemplars; `run()` dispatches the new `feedback` parameter |
| `src/diskarchiver/cli.py` | N/A | ✓ VERIFIED | New `--feedback` flag on the `classify` verb (lines 320-328), correctly scoped to work with `--tier2` |

All other artifacts from the prior verification (`config/categories.toml`, `config/taxonomy.md`, `classify/coverage.py`, `llm/protocol.py`, `llm/schema.py`/`validate.py`, adapters, `classify/excerpt.py`, `llm/estimate.py`, `classify/pilot.py`, `vision/thumbnails.py`, `commands/export.py`) are unchanged by this pass and remain at their prior verified status.

### Key Link Verification (Delta Only)

| From | To | Via | Prior Status | Current Status |
|------|----|----|--------------|-----------------|
| `feedback/miner.py` (exemplars) | `classify/tier2.run_tier2` (adapters) | `commands/classify.py::_run_tier2` -> `run_tier2(exemplars=...)` -> `item["exemplars"]` -> adapter `_build_payload` | ✗ NOT WIRED | ✓ WIRED | `cli.py --feedback` -> `_run_tier2(use_feedback=True)` -> `miner_mod.mine_corrections(conn).exemplars` -> `tier2_mod.run_tier2(exemplars=...)` -> `_run_placement`/`classify_ambiguous_trees` threads `item["exemplars"]` -> both real adapters render from `item.get("exemplars", [])`. Full chain traced and unit-tested end-to-end. |
| `vision/classify.py` (`item["thumbnail"]`) | adapter request payload | *(none)* | ✗ NOT WIRED (WR-04) | ✗ NOT WIRED — unchanged, out of scope | `_build_payload` in both adapters still never reads `item["thumbnail"]`; image bytes are read and hashed but never transmitted. This is a real, documented, optional-stretch (FR-C6) defect that was explicitly excluded from this gap-closure pass by instruction. It does not block any required truth. |

### Requirements Coverage (Delta Only)

| Requirement | Prior Status | Current Status | Evidence |
|-------------|--------------|-----------------|----------|
| FR-C2 | ✓ SATISFIED (WR-02 warning) | ✓ SATISFIED | Warning closed |
| FR-C5 | ⚠ PARTIAL | ✓ SATISFIED | WR-03 + WR-05 both closed |
| FR-C7 | ✗ BLOCKED (partial) | ✓ SATISFIED | Exemplar half now wired end-to-end |
| NFR-11 | ✓ SATISFIED (WR-01 warning) | ✓ SATISFIED | Warning closed |
| FR-C6 (optional) | ✗ NON-FUNCTIONAL | ✗ NON-FUNCTIONAL — unchanged | WR-04 explicitly out of scope; still a documented optional-stretch defect |

All other requirement statuses (FR-Q4, FR-C1, FR-C3, FR-C4, NFR-7, FR-C8, FR-S10, FR-Q5) are unchanged from the prior verification.

### Anti-Patterns Found (Delta Only)

| File | Line | Pattern | Prior Severity | Current Status |
|------|------|---------|-----------------|-----------------|
| `src/diskarchiver/llm/__init__.py` | 39 | `0.0.0.0` in `_LOCAL_HOSTS` | ⚠ Warning (WR-01) | ✓ RESOLVED |
| `src/diskarchiver/classify/placement_rules.py` | 154-156 | Unbounded substring path-token match | ⚠ Warning (WR-02) | ✓ RESOLVED |
| `src/diskarchiver/classify/tier2.py`, `tree_verdict.py`, `vision/classify.py` + both adapters | multiple | Exemplars computed into digest but never threaded onto `item["exemplars"]` | 🛑 Blocker (WR-03) | ✓ RESOLVED |
| `src/diskarchiver/classify/tree_verdict.py` | 225-250 | No `ORDER BY` on multi-tree sightings scan | ⚠ Warning (WR-05) | ✓ RESOLVED |
| `src/diskarchiver/vision/classify.py` | 191-199 + adapters | Thumbnail bytes read/hashed but never placed in the adapter's request payload | ⚠ Warning (WR-04, optional FR-C6) | ⚠ STILL OPEN — explicitly out of scope for this pass, unaffected |
| `src/diskarchiver/classify/pilot.py` / `commands/pilot.py` | 93-96 / 29-52 | Malformed hex id in labelled JSON raises uncaught `ValueError` | ℹ Info (WR-06) | ℹ STILL OPEN — low materiality, untouched, not a required must-have |

`ruff check` on every file changed by the gap-closure commits (`tier2.py`, `tree_verdict.py`, `vision/classify.py`, `llm/__init__.py`, `placement_rules.py`, `commands/classify.py`) → **All checks passed!** No new `TBD`/`FIXME`/`XXX` debt markers introduced.

### Test Suite

`uv run pytest -m "not slow" -q` → **495 passed, 4 skipped, 8 deselected** (85.80s) — 5 new tests over the prior baseline of 490 (2 in `test_exemplar_wiring.py`, 1 each in `test_llm_protocol.py`, `test_placement_rules.py`, `test_tree_verdict_propagation.py`). No regressions; the 4 skips are the same pre-existing endpoint-dependent skips as before.

Independently confirmed (not taken from `03-GAPFIX-SUMMARY.md`'s prose): re-ran the full suite directly, read the four new/changed test functions in full, and traced each fix's code path from CLI entry point through to the adapter render call.

### Human Verification Required

Unchanged from the prior verification — see YAML frontmatter `human_verification` block. Summary:

1. **Live 1k-object pilot + NFR-7 validation** — needs a real local LLM endpoint and a labelled slice; cannot be produced statically. (Unaffected by this gap-closure pass.)
2. **Live two-adapter parity proof (NFR-11)** — needs two real running local model servers. (Unaffected.)
3. **FR-C6 vision cost/benefit decision (OR-5) + WR-04 fix decision** — needs a real vision model install AND a decision on whether to fix WR-04 (image transport) first, since the slice currently cannot work as shipped. WR-04 was explicitly left untouched by this gap-closure pass per instruction.

No new human-verification items were introduced by the gap-closure round; item 4 from the prior report (the WR-01 factory-guard fix decision) is now RESOLVED and removed from this list.

### Gaps Summary

All four gaps identified in the prior `gaps_found` verification were independently re-verified by reading the actual changed source files (not `03-GAPFIX-SUMMARY.md`'s claims) and by re-running the full test suite:

- **FR-C7 exemplar wiring (WR-03)** — genuinely closed. `item["exemplars"]` is threaded onto every batch item in all three orchestrators (`tier2.py`, `tree_verdict.py`, `vision/classify.py`) immediately before the digest is computed and the provider is called, so render == digest by construction, not by convention. A real CLI path (`classify --tier2 --feedback`) now closes the loop from mined corrections to the model prompt. Verified against both the mock and the real `OpenAICompatProvider._build_payload`.
- **WR-01 (0.0.0.0 guard)** — genuinely closed. The wildcard is removed from the authoritative factory's `_LOCAL_HOSTS`; a direct test confirms rejection via both `base_url` and `host` forms for both real provider names.
- **WR-02 (path-token substring match)** — genuinely closed. Matching is now against a set of whole path segments, not `token in lowered`; the plural surface form is explicitly enumerated so the existing legitimate route is preserved.
- **WR-05 (non-deterministic multi-tree scan)** — genuinely closed. An explicit `ORDER BY` plus an in-Python "keep the lowest tree id" reduction removes the SQLite-iteration-order dependency; a two-skip-tree fixture with distinct confidences proves the correct, stable tree governs.

No regressions were found: the full non-slow suite passes at 495 (up from 490), `ruff` is clean on every touched file, and no new stub patterns, debt markers, or orphaned wiring were introduced by the fix commits.

The only remaining open items are the four PRE-EXISTING, EXPLICITLY-DEFERRED live-endpoint verifications (NFR-7 pilot, NFR-11 parity, FR-C6 vision model + the still-open WR-04 transport defect, optional pyarrow) — none of which were in scope for this gap-closure pass and all of which require a human with a real local LLM runtime to close. Because these constitute genuine, non-trivial human-verification items (not silent gaps), the phase status is **`human_needed`** rather than `passed`. Once a human completes the NFR-7 live pilot (the one true M2 gate requirement) and the NFR-11 parity check, Phase 3 can be marked fully passed; FR-C6/WR-04 and parquet remain optional/stretch and do not block that determination.

---

_Verified: 2026-07-08_
_Verifier: Claude (gsd-verifier)_
