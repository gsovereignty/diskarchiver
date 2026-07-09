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

1. Run the real Tier-2 pass against the live local model (config `[llm].provider` =
   `openai_compat` or `ollama`) so the catalog holds real LLM disposition/placement rows.
2. Run `uv run diskarchiver pilot --json` against the live catalog — NO labelled input.
   The gate is label-free: the deterministic Tier-1 rule is the pseudo-ground-truth for
   selection rule-agreement, and placement quality is judged by taxonomy-fit.
3. Review the five components — FR-C2 coverage ≥80%, taxonomy-fit (placements land in real
   folders; top-level-only → needs_review), **ZERO LLM selection skips accepted below the
   strict threshold**, selection rule-agreement on the decidable subset, and the NFR-7
   projection vs the 336 h ceiling. Note the calibrated `selection_skip_min_confidence` (from
   the selection rule-agreement curve); `placement_min_confidence` stays at its conservative
   default (misplacements are cheap/recoverable, FR-P6 — placement is gated by taxonomy-fit).
4. Write the calibrated `selection_skip_min_confidence` into `[classify]` in
   `diskarchiver.toml` (superseding the conservative pilot-tunable placeholder default) and
   re-run the full Tier-2 pass with it.
5. Run `uv run diskarchiver pilot --feedback --json` to mine the corrections gathered
   during review into exemplars + candidate Tier-1 rule proposals; approve any
   candidate rules into `categories.toml` by hand (never auto-applied, §8.6.1).

`test_pilot_bars.py::test_pilot_against_real_endpoint_is_the_m2_gate_artifact` is the
`@slow` placeholder for this run — it SKIPS whenever no localhost endpoint is reachable.

Disposition: **Deferred to a manual user run** — the M2 gate human-check. The pilot
machinery is complete and mock-verified; the live pass produces the actual gate
evidence. NFR-7 remains NOT validated live (estimator/projection code path only).

## 03-08 Task 2 — DEFERRED vision-model install + live vision run (blocking-human)

The 03-08 package-legitimacy checkpoint (Task 2: verify + pull a second, vision-capable
local model + the OR-5 de-scope decision) was resolved **"write code, defer model
install — KEEP the slice"**. The whole vision slice is written and mock-verified; NO
vision model was installed, pulled, or verified, and NO new dependency was added. The
vision adapter path reaches the model ONLY through the existing localhost-only
`get_provider` guard (DD-12/V9/T-3-02) — no cloud egress. `[vision].enabled` defaults
OFF, so the slice is inert until the user opts in.

**FR-C6 is NOT validated live** — only its code path exists (mock-verified). **FR-S10
(thumbnail sidecar) IS complete** — its code + tests pass without any endpoint (the
`@slow` real-binary thumbnail test runs when exiftool/sips/ffmpeg are present and skips
cleanly otherwise). No live vision integration test exists (there is no endpoint here);
the coarse-routing tests all run against the deterministic mock.

The user MUST, after completing the 03-06 runtime-install steps and only if the OR-5
cost/benefit justifies keeping the slice:

1. Verify a vision-capable model tag on ollama.com/library (or the MLX vision model's
   official card) — confirm provenance; the tag shipped in code is an `[ASSUMED-vision]`
   placeholder, never presented as verified. Pull/serve it on localhost ONLY.
2. Set the confirmed tag in `[vision].model` and turn on `[vision].enabled = true`.
3. Confirm the provider `probe()` reports `vision = True` for that model.
4. Run `uv run diskarchiver classify <slug> --vision` on a small EXIF-less subset and
   review the OR-5 numbers (added GB for thumbnails, added ingest-hours, accuracy delta
   vs no-vision on the EXIF-less population).
5. Decide per D3-08: KEEP the slice (calibrate any vision confidence threshold from the
   review) or DE-SCOPE it (set `[vision].enabled = false` — the rest of Phase 3 is
   unaffected). Both are acceptable.

Disposition: **Deferred to a manual user run** — end-of-phase human-check alongside the
pilot. Nothing was installed, pulled, or claimed verified in the 03-08 execution run.

## 03-09 Task 2 — DEFERRED pyarrow verify + install for the optional parquet export (blocking-human)

The 03-09 package-legitimacy checkpoint (Task 2: verify `pyarrow` on pypi.org before
adding it as an OPTIONAL dependency for parquet output) was resolved **"Write core,
defer parquet/pyarrow install"**. The FR-Q5 JSON/CSV export core is complete and green
with **zero new dependency**; the parquet code path exists behind a lazy `pyarrow`
import. **`pyarrow` was NOT installed, verified, or added to `pyproject.toml`/`uv.lock`.**
With pyarrow absent, `export --format parquet` raises a clean, actionable
`ClickException` (names the optional package, points at json/csv) — never a raw
`ImportError`, never a silent fallback. The `@pytest.mark.skipif` parquet round-trip
test SKIPS cleanly; the always-on clean-error test passes.

The user MUST, only if parquet output is actually wanted:

1. Verify `pyarrow` on pypi.org/project/pyarrow — confirm genuine Apache Arrow
   provenance, active maintenance, high downloads; note the version to pin.
2. Run the slopcheck/package-legitimacy protocol on pyarrow; confirm no [SUS]/[SLOP].
3. Add pyarrow ONLY under an optional extra (e.g. `[project.optional-dependencies]
   parquet = ["pyarrow==<verified-version>"]`) so the core install stays zero-dep, then
   `uv sync --extra parquet`.
4. Re-run `uv run pytest tests/unit/test_export.py -k parquet` — the skipif-gated
   round-trip test now RUNS and must pass; the clean-absence-error test will then skip.

Disposition: **Deferred to a manual user run** — lowest-priority M2 optional (D3-09),
NOT on the M2 gate. JSON/CSV cover the FR-Q5 pilot-inspection surface today; parquet is
a convenience the user can enable at will. Nothing was installed or verified in the
03-09 execution run.
