---
phase: 03-classification-m2
plan: 06
subsystem: llm-provider
tags: [nfr-7, nfr-11, fr-c8, openai-compat, ollama, run-estimator, localhost-only, urllib, structured-output]

# Dependency graph
requires:
  - phase: 03-classification-m2
    provides: "03-04 Provider protocol + Capabilities + get_provider factory (lazy adapter branches, local-only host guard) + single FR-C4 schema source (to_json_schema) + validate() + render_prompt + retry ladder (run_batch); 03-05 llm/batch.py token estimator + Tier-2 remainder/ambiguous-tree selection"
provides:
  - "llm/estimate.py — FR-C8 run estimator: objects → char-heuristic tokens → projected_wall_clock_hours at probed tokens/s × retry-overhead; hard caps (max_objects/max_hours) + enforce_caps(CapExceeded); within_nfr7 vs the 336 h NFR-7 ceiling (Task 1, prior session)"
  - "commands/estimate.py + `estimate` verb — read-only projection report + --json + clean cap refusal (Task 1, prior session)"
  - "llm/adapters/openai_compat.py — D3-02 OpenAI-compatible adapter (MLX/LM Studio/llama.cpp/vLLM), localhost-only, response_format from the FR-C4 schema, probe measures tokens/s + real enforces_grammar check"
  - "llm/adapters/ollama_native.py — D3-03 native Ollama adapter, localhost-only, /api/chat format:-schema + temperature 0, tokens/s from eval_count/eval_duration"
  - "tests/integration/test_two_adapter_parity.py — @pytest.mark.slow NFR-11 parity IT; skips cleanly when endpoints unreachable"
affects: [03-07, pilot, tier2-writer, vision]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Real Provider adapters are pure stdlib urllib.request POSTs to a localhost endpoint — zero new dependency (RESEARCH A2); MLX/Ollama are config choices, never code branches (NFR-11)"
    - "Both adapters reject a non-loopback host AT CONSTRUCTION (defence-in-depth with the get_provider factory guard) — DD-12/V9, no cloud egress ever"
    - "probe() derives tokens_per_sec from a real timed request (OpenAI usage / Ollama eval_count) and reports enforces_grammar only when a constrained round-trip actually validates (Pitfall 8: verify, don't assume; fail-safe False)"
    - "Adapter output is untrusted: message content is JSON-parsed then handed up to validate()+retry ladder unchanged — malformed output routes to review, never a garbage catalog row (T-3-06)"

key-files:
  created:
    - src/diskarchiver/llm/estimate.py
    - src/diskarchiver/commands/estimate.py
    - src/diskarchiver/llm/adapters/openai_compat.py
    - src/diskarchiver/llm/adapters/ollama_native.py
    - tests/unit/test_run_estimator.py
    - tests/integration/test_two_adapter_parity.py
  modified:
    - src/diskarchiver/cli.py
    - tests/unit/test_llm_protocol.py

key-decisions:
  - "Adapters accept the [llm] config dict and default base_url to the runtime's localhost default (MLX :8080/v1, Ollama :11434); model tag defaults to an [ASSUMED-…] placeholder — no name presented as verified pending the Task 2 checkpoint"
  - "One request per item (render_prompt is single-item) — matches the existing mock + retry-ladder contract; batching multiple items per prompt deferred as an optimisation"
  - "enforces_grammar is a real capability check, not a config flag: the probe validates the constrained round-trip and reports True only on conformance (Pitfall 8), defaulting False on any error"
  - "The parity IT asserts equality only on decision fields (disposition/skip_reason/category/needs_review + status); free-text rationale and dest_path_suggestion are excluded (Q-16)"

patterns-established:
  - "Pattern: localhost-only HTTP adapter — _require_local(base_url) raises at construction; module-level loopback set {localhost,127.0.0.1,::1}"
  - "Pattern: reachability-gated slow IT — a socket connect probe drives pytest.skip so the real-endpoint test never fails in a runtime-less environment"

requirements-completed: [FR-C8]

# Metrics
duration: ~30min (Task 3 continuation; Task 1 in a prior session)
completed: 2026-07-07
---

# Phase 3 Plan 06: FR-C8 Run Estimator + Two Local-Only Adapters (NFR-7/NFR-11) Summary

**FR-C8 run estimator turns the NFR-7 ~2-week ceiling into a hard-capped number, and the provider layer gains two real localhost-only runtimes — an OpenAI-compatible adapter (MLX/D3-02) and a native Ollama adapter (D3-03) — plus a reachability-gated two-adapter parity IT; the live runtime install and real NFR-7 validation are DEFERRED to a manual user run (blocking-human checkpoint resolved "write adapters, defer live install").**

## Performance

- **Duration:** ~30 min (Task 3 continuation run; Task 1 completed in a prior session)
- **Completed:** 2026-07-07T15:19Z
- **Tasks:** 2 of 3 executed as code (Task 1 estimator, Task 3 adapters); Task 2 (live install) deferred by user decision
- **Files modified:** 8 (6 created, 2 modified)

## Accomplishments
- **FR-C8 run estimator (Task 1, prior session):** `llm/estimate.py` projects `objects → est_tokens → projected_wall_clock_hours` (linear in object count, inverse in `tokens_per_sec`, × retry-overhead), reports `within_nfr7` against the fixed 336 h ceiling, and hard-caps a run over `max_objects`/`max_hours` (`enforce_caps` raises `CapExceeded`). The `estimate` verb renders it (+`--json`) and surfaces a refusal as a clean `ClickException`. This makes the NFR-7 ceiling **measurable** — it does NOT validate it live.
- **D3-02 OpenAI-compatible adapter:** `openai_compat.py` POSTs to a localhost `/v1/chat/completions` with `response_format` built from the single FR-C4 JSON-schema (temperature 0). `probe()` measures `tokens_per_sec` from `usage.completion_tokens` / wall-clock and reports `enforces_grammar` from a real constrained round-trip check (Pitfall 8; fail-safe False).
- **D3-03 native Ollama adapter:** `ollama_native.py` POSTs to a localhost `/api/chat` with the `format:` JSON-schema and `options.temperature=0`. `probe()` derives `tokens_per_sec` from Ollama's `eval_count`/`eval_duration` (ns) and applies the same enforcement check.
- **Localhost-only guard (T-3-02/DD-12/V9):** both adapters reject any non-loopback host **at construction** (`_require_local`), defence-in-depth with the `get_provider` factory guard — a remote endpoint never yields a working provider. Verified: constructing with `evil.example.com` / `10.0.0.5` raises.
- **NFR-11 two-adapter parity IT:** `test_two_adapter_parity.py` (`@pytest.mark.slow`) runs the SAME batch through both adapters and asserts identical catalog effects (decision fields only; rationale excepted). It **skips cleanly** via a socket-reachability probe when either endpoint is down — confirmed skipping in this run (nothing installed).
- **Zero new dependencies:** both adapters are pure stdlib `urllib.request` (RESEARCH A2); `pyproject.toml`/`uv.lock` unchanged.

## Task Commits

1. **Task 1: FR-C8 run estimator + hard caps + `estimate` command** (prior session) — `89f5123` (test) → `dcbd2c8` (feat)
2. **Task 2: Verify + install local runtimes / model tags** — **DEFERRED** (blocking-human checkpoint resolved "write adapters, defer live install"). Nothing installed, pulled, or verified this run. See `deferred-items.md`.
3. **Task 3: OpenAI-compat + native Ollama adapters + two-adapter parity IT** — `8421e81` (feat)

**Plan metadata:** (this SUMMARY + STATE.md + ROADMAP.md commit)

## Files Created/Modified
- `src/diskarchiver/llm/estimate.py` — FR-C8 estimator + `RunCaps`/`CapExceeded`/`enforce_caps` (Task 1).
- `src/diskarchiver/commands/estimate.py` — read-only `estimate` report + `--json` + refusal (Task 1).
- `src/diskarchiver/cli.py` — registered the `estimate` verb (Task 1).
- `src/diskarchiver/llm/adapters/openai_compat.py` — D3-02 localhost-only OpenAI-compatible adapter.
- `src/diskarchiver/llm/adapters/ollama_native.py` — D3-03 localhost-only native Ollama adapter.
- `tests/unit/test_run_estimator.py` — estimator math + cap-refusal + CLI tests (Task 1).
- `tests/integration/test_two_adapter_parity.py` — `@slow` NFR-11 parity IT (skips when endpoints absent).
- `tests/unit/test_llm_protocol.py` — updated one 03-04 test (see Deviations).

## Decisions Made
- Adapters default `base_url` to each runtime's localhost default and the model tag to an `[ASSUMED-…]` placeholder — the real, human-verified tag arrives via `[llm].model` after the Task 2 checkpoint.
- `enforces_grammar` is a genuine round-trip capability check (not a trusted config flag) and defaults False on any error (Pitfall 8).
- The parity IT compares only routing/decision fields; free text (rationale, dest_path_suggestion) is allowed to diverge (Q-16).

## Deviations from Plan

### Auto-fixed Issues

**1. [Rule 1 - Bug] Updated a 03-04 test whose "adapters don't exist yet" premise Task 3 invalidates**
- **Found during:** Task 3 (full non-slow suite run)
- **Issue:** `tests/unit/test_llm_protocol.py::test_get_provider_allows_localhost_forms` asserted that selecting `openai_compat` for a localhost host raises `ModuleNotFoundError` — a placeholder encoding the fact that the 03-06 adapter modules did not yet exist. Task 3 creates those modules, so the guard now passes and a real `Provider` is constructed; the test failed (`DID NOT RAISE`).
- **Fix:** Rewrote the assertion to its true intent — a localhost form now yields a constructed `Provider` (no raise) — matching the test's docstring ("a localhost endpoint is permitted").
- **Files modified:** tests/unit/test_llm_protocol.py
- **Verification:** `pytest tests/unit/test_llm_protocol.py` → 8 passed; full non-slow suite 452 passed, 3 skipped.
- **Committed in:** `8421e81` (Task 3 commit)

---

**Total deviations:** 1 auto-fixed (1 bug — a superseded test premise directly caused by this task's new modules).
**Impact on plan:** Necessary to keep the suite green; no scope creep. The change strengthens rather than weakens the local-only guard assertion.

## Issues Encountered
None beyond the test-premise update above.

## Threat Model Compliance
- **T-3-02 (Information Disclosure / cloud egress):** both adapters reject a non-loopback host at construction (`_require_local`); verified rejecting `evil.example.com` and `10.0.0.5`. No network path to any non-localhost endpoint exists.
- **T-3-SC (Tampering / [ASSUMED] package + model tags):** the blocking-human package-legitimacy checkpoint (Task 2) was NOT auto-approved; nothing was installed or pulled. Adapters ship `[ASSUMED-…]` placeholder model tags — no name presented as verified.
- **T-3-06 (Tampering / model output):** adapter output (message content) is JSON-parsed then handed unchanged to `validate()` + the retry ladder; malformed/truncated output routes to `needs_review`, never a garbage catalog row. `enforces_grammar` is verified, not assumed (Pitfall 8).
- **T-3-04 (Denial / oversized run):** FR-C8 `enforce_caps` refuses a run over `max_objects`/`max_hours`; `within_nfr7` surfaces the projection vs the 336 h ceiling before any commit.

## Deferred Work (for the phase verifier)

**NFR-7 is NOT validated live — only its estimator/code path exists.** The following are deferred to a manual, offline, localhost-only user run (logged in `deferred-items.md`, and gated by the resolved blocking-human checkpoint):

1. Verify `mlx-lm` on pypi.org/project/mlx-lm; `uv tool install mlx-lm` only after confirming.
2. Start its OpenAI-compatible server on localhost; confirm `/v1/chat/completions` responds ONLY on localhost.
3. Verify the pinned Qwen2.5-14B-class text model tag on its official card; download/serve it; set `[llm].model`.
4. Verify the native Ollama text model tag on ollama.com/library; `ollama pull <tag>`; confirm `ollama list`.
5. Confirm both endpoints are localhost-only, then run `uv run pytest tests/integration/test_two_adapter_parity.py -m slow` (currently SKIPS) and `uv run diskarchiver estimate` against a real probe to validate the NFR-7 ~2-week (336 h) ceiling with a measured `tokens_per_sec`.

## User Setup Required
**External local runtimes require manual, human-verified install before any real Tier-2 run.** See the 5 deferred steps above and `deferred-items.md`. No cloud service is ever configured (DD-12).

## Next Phase Readiness
- **Requirements marked complete this plan:** FR-C8 (estimator + hard caps + `estimate` command).
- **NOT marked complete:** NFR-7 (estimator/code path only — live compute-ceiling validation deferred); the NFR-11 two-adapter *parity live-proof* (adapters written and unit/protocol-verified; the real-endpoint parity assertion is the deferred `@slow` IT).
- **03-07 (pilot / M2 gate):** can drive real classification through `get_provider` once the user completes the deferred runtime install; the estimator + both adapters + the parity IT are in place to validate NFR-7 and prove runtime portability during the pilot.

## Self-Check: PASSED

Files verified on disk; Task 3 commit `8421e81` verified in git history. Full non-slow suite green (452 passed, 3 skipped); the `@slow` parity IT skips cleanly (1 skipped); ruff clean on all new files.

---
*Phase: 03-classification-m2*
*Completed: 2026-07-07*
