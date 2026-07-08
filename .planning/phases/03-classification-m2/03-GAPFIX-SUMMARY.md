# Phase 3 Gap Closure (post-verification)

**Date:** 2026-07-08
**Scope:** the four fixable verification/review gaps that are testable against the
deterministic `MockProvider` — no live LLM endpoint required. The deferred
live-endpoint items and **FR-C6 / WR-04 (vision blind-transmit)** were explicitly
OUT of scope for this pass and were left untouched by design.

Suite state after the pass: `uv run pytest -m "not slow" -q` → **495 passed, 4
skipped, 8 deselected** (490 baseline + 5 new tests). `ruff check` clean on every
changed file (the pre-existing `test_bundles.py` B007 was left as deferred).

Each gap was committed atomically.

## 1. FR-C7 few-shot exemplar wiring (WR-03) — the priority fix

**Commit:** `8b389fc`

Mined exemplars never reached the model and the digest/render seam diverged the
moment exemplars were non-empty. Two-part fix:

- **(a) Consistency / auditability.** `item["exemplars"] = list(exemplars)` is now
  threaded onto every batch item before the provider call in
  `classify/tier2.py::_run_placement`, `classify/tree_verdict.py::classify_ambiguous_trees`,
  and `vision/classify.py::classify_images`. Both real adapters render from
  `item.get("exemplars", [])`, so the rendered prompt now matches EXACTLY the
  exemplar list folded into `input_digest` (preserves FR-C5 idempotency; setting
  the key does not affect the digest, which `render_prompt` computes from its
  explicit `exemplars` argument, not the item dict).
- **(b) Real call path.** `classify <slug> --tier2 --feedback` (new `--feedback`
  flag on the `classify` verb, wired through `commands/classify.py::_run_tier2`)
  sources few-shot exemplars from `feedback.miner.mine_corrections` (read-only,
  deterministic) and passes them into `run_tier2(exemplars=...)`. Exemplars are
  additive context only — candidate Tier-1 rules remain human-approved-only
  (§8.6.1), nothing is auto-applied. The run event records the exemplar count.

**Tests (`tests/unit/test_exemplar_wiring.py`):**
- `test_mined_exemplars_reach_prompt_and_match_input_digest` — mines a non-empty
  exemplar block from seeded manual corrections, runs the real `run_tier2` against
  a render-capturing provider (mirrors what the adapters do), and asserts the item
  carries the exemplars, the exemplar JSON appears in the rendered prompt (not
  `(none)`), and the recorded `input_digest` is the BLAKE3 of exactly that
  rendered prompt (no divergence).
- `test_real_adapter_renders_the_threaded_exemplars` — asserts the same exemplar
  block is present in the system message the real `OpenAICompatProvider._build_payload`
  would POST (no network), and that dropping the threaded exemplars changes the
  digest — demonstrating why threading `item["exemplars"]` is what keeps
  digest == render.

## 2. WR-01 — localhost guard correctness

**Commit:** `9fe9069`

Removed the non-loopback wildcard `0.0.0.0` from `_LOCAL_HOSTS` in
`llm/__init__.py`, so the authoritative factory guard now matches the two real
adapters' strict `{localhost, 127.0.0.1, ::1}` set (DD-12/NFR-11/T-3-02 local-only
invariant).

**Test:** `tests/unit/test_llm_protocol.py::test_get_provider_rejects_wildcard_0_0_0_0`
— asserts `0.0.0.0` is not in `_LOCAL_HOSTS` and is rejected by the factory via
`base_url` and `host` forms.

## 3. WR-02 — Tier-1 path-token matching

**Commit:** `bfcd68a`

`classify/placement_rules.py::classify_object` now splits each parent path into its
components and compares path-signal tokens against whole SEGMENTS instead of
unbounded substrings, so `"tax"` no longer matches `taxonomy`/`syntax` and
`"legal"` no longer matches `paralegal`. The doc-family-only rule is preserved
(images are never rerouted, RESEARCH Pitfall-7). The plural surface form
`"invoices"` was enumerated explicitly alongside `"invoice"` (segment-exact
matching requires each real folder form to be listed), preserving the legitimate
`invoices/ → documents` routing the m1 fixture depends on.

**Test:** `tests/unit/test_placement_rules.py::test_path_token_matches_whole_segment_not_substring`
— proves `taxonomy`/`syntax`/`paralegal` no longer false-match while a real
whole-segment `tax` hit (bare and nested) still places.

## 4. WR-05 — deterministic multi-tree scan

**Commit:** `ff7fd31`

`classify/tree_verdict.py::propagate` now scans member sightings with an explicit
`ORDER BY hash, tree_instance_id` and captures the LOWEST governing tree id, so an
object that is a member of more than one skip tree records a stable
`confidence`/`input_digest` across re-runs instead of one that depended on SQLite
row-iteration order (narrowed FR-C5 idempotency). Category was already
deterministic via `reason_precedence`.

**Test:** `tests/unit/test_tree_verdict_propagation.py::test_multi_tree_member_confidence_is_deterministic`
— an object under two skip trees (distinct confidences/digests) records the lower
tree id's values, reproduced byte-identically on re-run.

## Left out of scope (by design)

- **FR-C6 / WR-04** — vision image transport (blind-transmit): explicitly excluded
  from this pass. `vision/classify.py` had `item["exemplars"]` threaded for
  digest/render consistency only (part (a)); the image-transport defect is
  untouched.
- Deferred live-endpoint items (NFR-7 1k pilot, NFR-11 two-adapter parity,
  live vision model, `pyarrow`/parquet) remain deferred as previously documented.

## Commits

| Gap | Commit |
|-----|--------|
| WR-01 localhost guard | `9fe9069` |
| WR-02 path-token segment match | `bfcd68a` |
| WR-05 deterministic multi-tree scan | `ff7fd31` |
| FR-C7 exemplar wiring (WR-03) | `8b389fc` |
