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
