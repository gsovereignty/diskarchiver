# Deferred items — Phase 03 (classification / M2)

Out-of-scope discoveries logged during plan execution (not fixed; not caused by
the current task's changes).

| Found during | File | Issue | Disposition |
|--------------|------|-------|-------------|
| 03-03 (full-suite ruff run) | `tests/unit/test_bundles.py:85` | Ruff B007: unused loop variable `ext` in `test_flat_never_bundle_excluded_even_if_dir` (rename to `_ext`). Pre-existing (present at HEAD~3, before 03-03). | Deferred — unrelated Phase-2 test file, out of scope for 03-03. Trivial one-line fix for a future quick pass. |

## 03-06 Task 2 — DEFERRED live local-runtime install + NFR-7 validation (blocking-human)

The 03-06 package-legitimacy checkpoint (Task 2) was resolved as **"Write adapters,
defer live install"**. The adapter code exists and is unit-verified against the mock;
the two-adapter parity IT and the *live* NFR-7 compute-ceiling validation are DEFERRED
until the user manually installs and verifies the real local runtimes. **NFR-7 is NOT
validated live — only its estimator/code path exists.**

The user MUST perform these 5 steps (offline, localhost only) before real NFR-7
validation and before any Tier-2 pilot run:

1. Verify `mlx-lm` on pypi.org/project/mlx-lm — confirm it is the genuine ml-explore
   package and note the current version; `uv tool install mlx-lm` only after confirming.
2. Start its OpenAI-compatible server on localhost; confirm `/v1/chat/completions`
   responds on `http://localhost:8080/v1` (or set `[llm].base_url`) and ONLY on localhost.
3. Verify the pinned Qwen2.5-14B-class text model tag on its official card; download/serve
   it; set the confirmed tag in `[llm].model` (adapters ship an `[ASSUMED-…]` placeholder).
4. Verify the native Ollama text model tag on ollama.com/library, then `ollama pull <tag>`;
   confirm `ollama list` shows it; Ollama listens on `http://localhost:11434`.
5. Confirm both endpoints are reachable ONLY on localhost, then run
   `uv run pytest tests/integration/test_two_adapter_parity.py -m slow` (it currently
   SKIPS) and `uv run diskarchiver estimate` against a real probe to validate the NFR-7
   ~2-week (336 h) ceiling with a measured `tokens_per_sec`.

Disposition: **Deferred to a manual user run** — end-of-phase human-check alongside the
pilot. Nothing was installed, pulled, or claimed verified in the 03-06 execution run.

## 03-07 Task 1 — DEFERRED live 1k-object pilot run (the M2 gate artifact)

The pilot harness (`classify/pilot.py`), the `pilot` command, and the FR-C7 miner
(`feedback/miner.py`) were built and fully exercised against the deterministic MOCK
provider (`test_pilot_bars.py`, `test_feedback_miner.py` — green). **No live 1k-object
pilot was run** — there is NO local LLM endpoint in this environment (the runtime
install was deferred in 03-06, above). The real gate run is therefore DEFERRED.

The user MUST, after completing the 5 runtime-install steps above:

1. Assemble/label the 1k-object slice (a JSON list of `{"id","stage",
   "gold_disposition"|"gold_category"}` records; ids = catalog object hex hashes /
   `tree:<hex>`), sized to the real corpus.
2. Run `uv run diskarchiver pilot --labelled <slice.json> --json` against the live
   local model (config `[llm].provider` = `openai_compat` or `ollama`).
3. Review the D3-10 bars — **ZERO unreviewed disposition false-skips** and **≈90%
   correct placement bucket** — the calibrated D3-11 thresholds
   (`disposition_skip_min_confidence`, `placement_min_confidence`), and the NFR-7
   projection vs the 336 h ceiling.
4. Write the calibrated thresholds into `[classify]` in `diskarchiver.toml`
   (superseding the conservative pilot-tunable placeholder defaults) and re-run the
   full Tier-2 pass with them.
5. Run `uv run diskarchiver pilot --feedback --json` to mine the corrections gathered
   during review into exemplars + candidate Tier-1 rule proposals; approve any
   candidate rules into `categories.toml` by hand (never auto-applied, §8.6.1).

`test_pilot_bars.py::test_pilot_against_real_endpoint_is_the_m2_gate_artifact` is the
`@slow` placeholder for this run — it SKIPS whenever no localhost endpoint is reachable.

Disposition: **Deferred to a manual user run** — the M2 gate human-check. The pilot
machinery is complete and mock-verified; the live pass produces the actual gate
evidence. NFR-7 remains NOT validated live (estimator/projection code path only).
