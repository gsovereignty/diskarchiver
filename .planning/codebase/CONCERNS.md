# Codebase Concerns

**Analysis Date:** 2026-07-10

## Tech Debt

**Tier-1 placement kind-vocabulary mismatch (0% coverage, top M2 blocker):**
- Issue: `placement_rules.py::_kind_destination` (`src/diskarchiver/classify/placement_rules.py:94-137`) resolves each object's `files.kind` via a plain `tier1_map.get(kind)` against `config/categories.toml`'s `[tier1_category_map]` (`config/categories.toml:57`). The two vocabularies never intersect: the scanner records coarse MIME families (`image`, `document`, `text`, `audio`, `video`, `archive`, `NULL`) while the map's keys are fine-grained composite kinds (`image_raster+exif_camera`, `image_raw`, `video+camera_metadata`, `audio+music_tags`, `docs_*`, `archives|disk_images`). Every object resolves to `None` and falls through to the Tier-2 remainder.
- Files: `src/diskarchiver/classify/placement_rules.py:94-137`, `config/categories.toml:57`, `src/diskarchiver/scan/` (the coarse `files.kind` producer).
- Impact: verified live on the real ADATA corpus (65,380 objects) — Tier-1 placement coverage reads 0.0% against an ≥80% M2 gate bar; the NFR-7 wall-clock projection is computed over the *entire* corpus as Tier-2 remainder (~661h vs a 336h ceiling, ~2x over). Compounding: `exif` is populated on only 1,418/89,426 file rows, so even a vocabulary fix leaves the EXIF-gated `memories/photos|videos` and `library/music` rules unable to fire for ~61k images without a metadata-extraction pass first.
- Fix approach: reconcile the vocabulary — either make the scan/selection stage emit the fine-grained kinds the rule pack expects (preferred, matches rule-pack design intent), or add coarse bare-kind entries (`image`, `document`, `audio`, `video`, `archive`, `text`) to `tier1_category_map` as a cheaper fallback, plus add an EXIF-extraction pass. Captured in `.planning/todos/pending/2026-07-10-fix-tier-1-placement-kind-vocabulary-mismatch-0pct-coverage.md`.

**Classification (L6/L7) executed against a pre-pipeline catalog, marked "Done, provisional":**
- Issue: per `.planning/STATE.md`, Tier-1/Tier-2 classification was built and run against the raw scan catalog before the L2 (unit lock-in), L3 (selection), L4 (dedup), and L5 (ingest/CAS) layers existed. There is no unit-lock corpus, no selection-stage corpus, no dedup pass, and no CAS-backed excerpts feeding classification yet.
- Files: `.planning/ROADMAP.md` (L6/L7 status), `.planning/STATE.md`, `src/diskarchiver/classify/`, `src/diskarchiver/selection/`.
- Impact: all current Tier-1/Tier-2 coverage numbers, the dry-run 300/300 placement result, and the kind-vocabulary blocker above are measured against a superseded corpus shape; classification must be re-run once L2-L5 land, and any tuning done now (thresholds, rule packs) may not transfer.
- Fix approach: treat current classify results as provisional; re-run `classify --tier1`/`--tier2` against the L5 keep-set once the unit/selection/dedup/CAS layers are complete, then re-gate M2.

**Vision (FR-C6) image-transport gap — thumbnail bytes never reach the model:**
- Issue: `vision/classify.py:184-199` reads the destination thumbnail sidecar and sets `item["thumbnail"] = thumbnail`, but neither adapter's payload builder reads that key. `llm/adapters/openai_compat.py::_build_payload` (`src/diskarchiver/llm/adapters/openai_compat.py:115-135`) and `llm/adapters/ollama_native.py::_build_payload` (`src/diskarchiver/llm/adapters/ollama_native.py:109-124`) both construct `messages` from `rendered.system`/`rendered.data` text only — no image content block, no base64 embedding, no `images:` field.
- Files: `src/diskarchiver/vision/classify.py:184-199`, `src/diskarchiver/llm/adapters/openai_compat.py:115-135`, `src/diskarchiver/llm/adapters/ollama_native.py:109-124`.
- Impact: if `[vision].enabled` is turned on (it defaults `False` per `vision/thumbnails.py:51-58`, so the slice is inert today), every vision "verdict" would actually be a text-only completion with no image ever transmitted — a silent correctness gap, not a crash. Currently masked because the slice is off by default and no live vision model has been installed (`.planning/phases/03-classification-m2/deferred-items.md`, "03-08 Task 2").
- Fix approach: before enabling `[vision].enabled`, extend both adapters' `_build_payload` to embed the thumbnail bytes as an image content part (OpenAI-compatible `image_url`/base64 data URL for `openai_compat`; Ollama's `images: [base64...]` field for `ollama_native`), gated on `caps.vision`.

**openai_compat `max_context` requires manual config, fails cryptically when absent:**
- Issue: `self._max_context = int(cfg.get("max_context", 0) or 0)` (`src/diskarchiver/llm/adapters/openai_compat.py:110`) reads `max_context` from config only — it is never probed/detected from the endpoint. When `[llm]` omits it, the Tier-2 batch packer aborts the whole run with `ValueError: cannot pack Tier-2 batches against an un-probed context window (max_context <= 0); probe the provider first` (`src/diskarchiver/llm/batch.py:85`), which does not name the fix.
- Files: `src/diskarchiver/llm/adapters/openai_compat.py:110,147`, `src/diskarchiver/llm/batch.py:85`.
- Impact: a user standing up MLX per the documented setup has no `max_context` in `diskarchiver.toml` and hits this on the very first `classify --tier2` run; discovered live during quick `260709-c73`/`260709-ek1`, worked around by manually adding `max_context = 32768`.
- Fix approach: probe the endpoint for model context length where available (e.g. `/v1/models` metadata) in `probe()`; when it still can't be determined, make the packer's error name the exact remedy ("set `[llm] max_context` in diskarchiver.toml to the model's context window"). Captured in `.planning/todos/pending/2026-07-09-openai-compat-adapter-should-auto-detect-max-context.md`.

**Coverage reporting is Tier-1-only; Tier-2 LLM placements are invisible to it:**
- Issue: `classify --coverage` / `taxonomy_fit_report` query `tier='rule'` placements exclusively (`coverage._PLACEMENT_VOLUME_SQL`, `coverage._PLACED_KEEP_SQL` in `src/diskarchiver/classify/coverage.py`). After the bounded Tier-2 dry-run placed 300 objects via the LLM, `--coverage` still reported `0.0% (0/64903)` because those rows are `tier='llm'`, not `tier='rule'`.
- Files: `src/diskarchiver/classify/coverage.py`, `src/diskarchiver/commands/classify.py`.
- Impact: the label-free M2 gate's operational quality metrics (auto-placement rate, per-bucket Tier-2 volume, review-queue size) cannot currently be read from `--coverage` at all — only the narrower FR-C2 Tier-1-only number is visible.
- Fix approach: add a `--tier2`/`--all-tiers` report variant over `tier='llm'` rows (auto-placement rate at `placement_min_confidence`, per-bucket Tier-2 volume, review-queue size), keeping the existing Tier-1 number as a distinct, correct measurement. Captured in `.planning/todos/pending/2026-07-09-coverage-report-is-tier1-only-add-tier2-placement-metrics.md`.

**Keep/discard principle not encoded as rules — Bitcoin/blockchain data has no skip bucket:**
- Issue: the intended governing heuristic ("re-obtainable ⇒ skip-eligible; user-generated/irreplaceable ⇒ keep") is not written into SPEC, the `SKIP_REASONS` vocabulary (`src/diskarchiver/llm/schema.py`), or `selection/rules.py`. Large re-downloadable payloads like `.bitcoin` block data have no clean `skip_reason` (not `application`/`installer`/`cache`/`junk`/`os`) and are only handled via manual `scan --exclude` today.
- Files: `src/diskarchiver/selection/rules.py`, `src/diskarchiver/selection/wordlists/`, `src/diskarchiver/llm/schema.py` (`SKIP_REASONS`), `src/diskarchiver/llm/prompt.py`, `config/junk.toml`.
- Impact: ambiguous large regenerable trees fall through to the Tier-2 LLM remainder or require manual intervention rather than a confident rule skip, inflating both the review load and the Tier-2 wall-clock budget.
- Fix approach: add a `regenerable`/`redownloadable` `SKIP_REASONS` value, encode obvious re-downloadable classes (blockchain dirs, package caches, OS trees) as rule-pack rules, and state the principle in the Tier-2 disposition prompt. Captured in `.planning/todos/pending/2026-07-09-encode-keep-discard-principle-re-downloadable-skip-user-gene.md`.

**Health-halted scans are not resumable — forces a full re-hash:**
- Issue: `commands/scan.py`'s resume query only continues generations with status `IN ('running','interrupted')`; a `halted-health` generation (drive-health monitor tripped, e.g. a >300s single-read hang on a bad sector) is excluded, so re-running `scan <slug>` opens a brand-new generation and re-hashes the entire drive from scratch.
- Files: `src/diskarchiver/commands/scan.py`, `src/diskarchiver/scan/pipeline.py`.
- Impact: hit live on the ADATA drive — a scan halted after successfully hashing 80,362 files/523GB on a single junk 11.8GB over-carve file; resuming naively would cost a full ~2.5h re-hash of already-completed work. This is exactly backwards for the failing/marginal media the tool exists to evacuate.
- Fix approach: include `'halted-health'` in the resume-eligible status set, reuse the existing `skip_paths` predicate (hash OR error OR excluded_reason) to skip already-finished paths, and require the user to `--exclude` the offending path (or `--accept-risk`) to get past the specific bad sector on resume — recording the halt/resume in the events audit trail so the completeness proof stays honest. Captured in `.planning/todos/pending/2026-07-08-health-halted-scan-should-be-resumable-not-full-re-hash.md`.

**No pre-scan survey — large irrelevant trees are discovered mid-hash:**
- Issue: exclusions must be known up front (`scan --exclude PATTERN`); there is no cheap metadata-only "what's big here" pass before committing to a full byte-level hash of a drive.
- Files: `src/diskarchiver/commands/scan.py`, `src/diskarchiver/scan/walk.py`, `src/diskarchiver/scan/exclude.py`.
- Impact: hit live on the ADATA drive — a full `.bitcoin` node (~9k block files) and two ~145GB `.dmg` disk images dominated the drive; the first scan spent time hashing `.bitcoin` before the user knew to exclude it.
- Fix approach: add a `scan --survey`/`--dry-run` metadata-only walk (stat only, no BLAKE3) that ranks largest directory subtrees and files and optionally emits ready-to-paste `--exclude` patterns. Captured in `.planning/todos/pending/2026-07-08-pre-scan-survey-to-flag-large-dirs-and-files-for-exclusion.md`.

## Known Bugs

**No currently-open functional bugs identified in unit/integration tests.** `ruff check .` passes clean (all rules) and `pytest -m "not slow"` is 517 passed / 4 skipped / 1 failed (the NFR-4 perf regression below) as of this analysis.

## Security Considerations

**Local-only LLM boundary is a runtime config invariant, not a network-level guarantee:**
- Risk: the "no cloud, ever" guarantee (DD-12, NFR-11) for LLM classification depends entirely on `[llm].base_url`/`[vision]` config pointing at `localhost`; nothing in `llm/adapters/openai_compat.py` or `ollama_native.py` enforces the endpoint is actually loopback (e.g. no `is_loopback_address` check on the configured URL before dispatching requests).
- Files: `src/diskarchiver/llm/adapters/openai_compat.py`, `src/diskarchiver/llm/adapters/ollama_native.py`, `src/diskarchiver/config.py`.
- Current mitigation: documentation and deferred-items notes repeatedly state endpoints must be confirmed reachable "ONLY on localhost" as a manual human verification step (`.planning/phases/03-classification-m2/deferred-items.md`).
- Recommendation: add a defensive runtime check that rejects/warns on a non-loopback `base_url` before any classify/vision run, so the no-cloud invariant is enforced in code, not only by user discipline.

**`[ASSUMED-*]` model tags are placeholders, never presented as verified:**
- Risk: `_ASSUMED_MODEL` (`src/diskarchiver/llm/adapters/openai_compat.py:46`, `ollama_native.py:42`) and `_ASSUMED_VISION_MODEL` (`src/diskarchiver/vision/classify.py:50`) are bracketed placeholder model tags used until a human manually verifies package/model legitimacy and sets the real tag in config. This is a deliberate, documented design choice (package-legitimacy checkpoint), not a bug — but any code path that reaches production with an unset `[llm].model`/`[vision].model` will silently address a nonexistent model tag rather than failing loudly.
- Files: `src/diskarchiver/llm/adapters/openai_compat.py:45-46`, `src/diskarchiver/llm/adapters/ollama_native.py:41-42`, `src/diskarchiver/vision/classify.py:47-50`.
- Current mitigation: `.planning/phases/03-classification-m2/deferred-items.md` documents the required manual verification steps before any live run.
- Recommendation: no code change needed if the manual verification step is always followed before a real Tier-2/vision run; consider a startup check that refuses to run against an `[ASSUMED-*]` tag without an explicit `--i-verified-this-model` acknowledgement flag, to make the safeguard structural rather than procedural.

## Performance Bottlenecks

**NFR-4 dedup "dupes" report exceeds its 30s budget at 10M-row scale (currently failing test):**
- Problem: `tests/integration/test_scale_bench.py::test_dupes_under_30s_at_10m_rows` fails as of this analysis — the combined `dedup.reports` path (`overall_duplicate_factor` + `per_drive_duplicate_factor` + `largest_duplicate_groups` + `drive_novelty`) takes 34.57s against a synthetic 10M-row/4M-unique-object catalog, against a 30.0s budget (`_DUPES_BUDGET_S` in `tests/integration/test_scale_bench.py:44`).
- Files: `src/diskarchiver/dedup/reports.py` (`overall_duplicate_factor`, `per_drive_duplicate_factor`, `largest_duplicate_groups`, `drive_novelty`), `tests/integration/test_scale_bench.py:241`.
- Cause: `reports.py` layers multiple `GROUP BY`/subquery aggregations over the `v_object_locations`/`v_dupes`/`v_drive_novelty` views per call rather than sharing a single pass; at the project's stated scale envelope (≤50M raw files, 2x design margin), four sequential full-catalog aggregation queries compound past budget.
- Improvement path: profile with `EXPLAIN QUERY PLAN` per query (the module doc references this discipline from 02-15); consider computing the four reports from one combined query/materialized temp view, or accept a documented budget increase if 34.57s at 2x margin (10M of a ≤50M-file design ceiling) is judged acceptable — but the test is currently RED and should not be left failing silently.

**Single dedicated catalog-writer thread is a hard serialization point:**
- Problem: `CatalogWriter` (`src/diskarchiver/catalog/writer.py`) is the sole SQLite write connection for the entire tool — every concurrent drive pipeline funnels through one bounded queue (`DEFAULT_QUEUE_MAXSIZE = 10_000`), batching at 500 rows/5s.
- Files: `src/diskarchiver/catalog/writer.py:19-30`.
- Cause: SQLite permits exactly one writer globally even in WAL mode — this is a deliberate, well-documented architectural choice (SPEC §11.1, RESEARCH Pattern 1), not an oversight.
- Improvement path: no action needed unless a future NFR-13 (near-linear multi-drive scaling) benchmark shows the writer thread itself (rather than I/O) is the bottleneck; if so, larger batch sizes or write-ahead batching heuristics are the likely lever, not multiple writers (that path is architecturally closed).

## Fragile Areas

**Tier-1 kind-vocabulary coupling between scan and classify:**
- Files: `src/diskarchiver/scan/` (kind detection), `src/diskarchiver/classify/placement_rules.py`, `config/categories.toml`.
- Why fragile: the two subsystems were authored against different kind vocabularies (see Tech Debt above) with no shared enum/constant or contract test enforcing they intersect — a silent 0%-coverage failure mode with no exception raised.
- Safe modification: any change to `files.kind` values in the scanner or to `tier1_category_map` keys in `categories.toml` should be paired with a coverage assertion test (e.g. every kind value emitted by the scanner has at least one non-empty resolution path in `tier1_category_map`, or is intentionally routed to Tier-2).
- Test coverage: `tests/unit/test_placement_rules.py`, `tests/integration/test_tier1_coverage.py` exist but did not catch the real-corpus 0% coverage — they likely exercise the fine-grained vocabulary directly rather than the scanner's actual coarse output. Worth extending to cover the true `files.kind` distribution.

**Vision text/image transport boundary:**
- Files: `src/diskarchiver/vision/classify.py`, `src/diskarchiver/llm/adapters/openai_compat.py`, `src/diskarchiver/llm/adapters/ollama_native.py`.
- Why fragile: `item["thumbnail"]` is attached by the vision layer but silently dropped by both adapters with no error, warning, or test asserting image bytes actually reach the wire — a classic "plumbing exists on both ends, not connected in the middle" gap that only manifests once `[vision].enabled=true` and a real vision model is wired up.
- Safe modification: before enabling the vision slice, add an adapter-level test asserting the outgoing HTTP payload contains the thumbnail bytes (base64/image-part) whenever `item.get("thumbnail")` is present.
- Test coverage: `tests/unit/test_thumbnails.py`, `tests/integration/test_vision_classify.py` exist and pass, but (per the module's own design notes) all vision-routing tests run against the deterministic mock adapter, which does not model wire-payload shape.

**`disposition` naming survives as an internal DB/schema vocabulary token after the `selection/` rename:**
- Files: `src/diskarchiver/llm/schema.py:82-83` (stage token stays `"disposition"` by design), `src/diskarchiver/classify/coverage.py`, `src/diskarchiver/classify/tier2.py`, `src/diskarchiver/llm/batch.py`, `src/diskarchiver/llm/retry.py`, `src/diskarchiver/llm/prompt.py` (all use `stage='disposition'` as a literal SQL/schema string).
- Why fragile: the module `disposition/` was renamed to `selection/` on 2026-07-09 (quick `260709-k2o`), but `"disposition"` remains the on-wire/on-disk stage token in the `classifications` table and JSON schema by explicit, documented decision (avoids a data migration). A future contributor searching for "disposition" in the codebase will find it live and current in SQL/schema code, not dead — this is intentional but easy to misread as leftover debt.
- Safe modification: do not rename the `stage='disposition'` token without a catalog migration; any new code should follow the existing convention (Python module/API surface = `selection`, persisted stage value = `"disposition"`).
- Test coverage: `tests/unit/test_selection.py`, `tests/unit/test_schema_and_retry.py` exercise this boundary.

## Scaling Limits

**Design envelope:** ≤50 drives, ≤100TB raw, ≤50M raw files, ≤20M unique objects, with a stated 2x design margin (per `CLAUDE.md`/SPEC §NFR-2).

**Dedup reporting at 10M rows / 4M unique objects:** current capacity measured at 34.57s for the combined `dupes` report (see Performance Bottlenecks) — already over the 30s budget at roughly 1/5 of the raw-file ceiling and 1/5 of the unique-object ceiling. Scaling path: query consolidation/indexing work is needed before reaching the stated 50M-file ceiling if the 30s budget is to hold at full scale, not just at the current 10M-row benchmark point.

**Single catalog writer thread:** bounded queue of 10,000 batched `(sql, rows)` entries at 500 rows/5s batching — not yet benchmarked against the full ≤50M-file / ≤20M-unique-object ceiling for write throughput (only read-path dedup reporting has a scale benchmark today, per `tests/integration/test_scale_bench.py`).

## Dependencies at Risk

**`pyarrow` (optional, not yet installed) for parquet export:**
- Risk: `commands/export.py:160-171` gates `--format parquet` behind a lazy `pyarrow` import; the package legitimacy verification + install was explicitly deferred (`.planning/phases/03-classification-m2/deferred-items.md`, "03-09 Task 2") and `pyarrow` is not in `pyproject.toml`/`uv.lock`.
- Impact: `export --format parquet` raises a clean `ClickException` today (not a bug — documented, tested clean-absence behavior via `tests/unit/test_export.py`), but parquet output is entirely unavailable until a human verifies and installs the dependency.
- Migration plan: none needed unless parquet output is actually wanted; JSON/CSV cover the FR-Q5 pilot-inspection surface today.

**Local LLM runtimes (MLX / Ollama) — verified-but-not-installed in this environment:**
- Risk: `llm/adapters/openai_compat.py` and `ollama_native.py` are unit-tested only against the mock provider; no live runtime is installed in this repo's environment, so NFR-7 (throughput ceiling) and NFR-11 (two-adapter parity) are validated only at the code/estimator level, not against a real model.
- Impact: `tests/integration/test_two_adapter_parity.py` and the real-endpoint pilot test in `tests/integration/test_pilot_bars.py` SKIP whenever no localhost endpoint is reachable — this is the current state of this environment.
- Migration plan: none required in-repo; this is a documented, deliberate "blocking-human" checkpoint per `.planning/phases/03-classification-m2/deferred-items.md` — the user must independently verify and install mlx-lm/Ollama per `memory/mlx-endpoint-setup.md` before live validation.

## Missing Critical Features

**`watch` (Living Archive, M6/L11) is not implemented:**
- Problem: CLAUDE.md's project description states the tool "becomes a living archive" via a continuous `watch` service on `INGEST/`, but no `watch` command, `watchdog` dependency, or INGEST-monitor code exists yet (`grep` for `watchdog`/`def watch` in `src/diskarchiver` returns nothing beyond SPEC references).
- Blocks: continuous unattended ingest (FR-W1-W6); this is expected — per `.planning/ROADMAP.md`, L11 (Living Archive) is a planned future layer (M6), not yet started. The current milestone position is L2 (Unit lock-in) per `.planning/STATE.md`.

**Linux/Windows platform adapters are stub `NotImplementedError` skeletons:**
- Problem: `src/diskarchiver/platform/linux.py` (25 lines) and `src/diskarchiver/platform/windows.py` (27 lines) implement the `Platform` interface (`volume_identity`, `mount_source_readonly`, `query_smart`, `read_birthtime`) with every method raising `NotImplementedError` — by explicit design ("skeletal in M0 ... full parity is M6 (NFR-12)", `src/diskarchiver/platform/linux.py:1-11`).
- Blocks: any real (non-macOS) drive campaign or CI smoke test today; `tests/unit/test_platform.py:91` parametrizes both classes but only to assert the `NotImplementedError` contract, not real behavior.

## Test Coverage Gaps

**Full test suite currently has one failing test:** `tests/integration/test_scale_bench.py::test_dupes_under_30s_at_10m_rows` (see Performance Bottlenecks) — 517 passed, 4 skipped, 1 failed, 8 deselected (`-m "not slow"`) as of this analysis. This is a real, currently-red gate, not a hypothetical gap.

**Tier-1 placement coverage tests don't reflect the real scanner's kind vocabulary:**
- What's not tested: `tests/unit/test_placement_rules.py` and `tests/integration/test_tier1_coverage.py` did not catch the real-corpus 0%-coverage failure (verified live against `catalog_adata.sqlite`, 65,380 objects) — suggesting these tests exercise `tier1_category_map`'s fine-grained keys directly rather than the scanner's actual coarse `files.kind` output.
- Files: `tests/unit/test_placement_rules.py`, `tests/integration/test_tier1_coverage.py`, `src/diskarchiver/scan/`.
- Risk: any future change to either side of the kind-vocabulary boundary can silently regress coverage to 0% again without a test failing.
- Priority: High — directly blocks the M2 gate per `.planning/todos/pending/2026-07-10-fix-tier-1-placement-kind-vocabulary-mismatch-0pct-coverage.md`.

**Vision adapter payload shape (image transport) is untested at the wire level:**
- What's not tested: no test asserts that `item["thumbnail"]` bytes actually appear in the outgoing HTTP payload built by `openai_compat._build_payload` or `ollama_native._build_payload` when vision is enabled.
- Files: `src/diskarchiver/vision/classify.py`, `src/diskarchiver/llm/adapters/openai_compat.py`, `src/diskarchiver/llm/adapters/ollama_native.py`, `tests/integration/test_vision_classify.py`.
- Risk: the WR-04 image-transport gap (see Tech Debt) could persist through further vision-slice development without a failing test.
- Priority: Medium — the slice is off by default (`[vision].enabled=false`) so no user-facing impact today, but it must be closed before that default is flipped.

**No live-endpoint validation for NFR-7 (throughput ceiling) or NFR-11 (adapter parity) in this environment:**
- What's not tested: `tests/integration/test_two_adapter_parity.py` and the real-endpoint slice of `tests/integration/test_pilot_bars.py` SKIP without a reachable localhost LLM endpoint.
- Files: `tests/integration/test_two_adapter_parity.py`, `tests/integration/test_pilot_bars.py`.
- Risk: throughput/parity claims rest entirely on mock-provider tests + one manual dry-run (300/300 placements) until a human completes the deferred runtime-install checkpoint.
- Priority: Medium — deliberate, documented "blocking-human" deferral (`.planning/phases/03-classification-m2/deferred-items.md`), not an oversight.

---

*Concerns audit: 2026-07-10*
