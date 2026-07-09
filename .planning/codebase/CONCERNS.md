# Codebase Concerns

**Analysis Date:** 2026-07-09

## Tech Debt

**Vision-classification image transport gap (WR-04, FR-C6/optional, still open):**
- Issue: `vision/classify.py::classify_images` reads thumbnail sidecar bytes, sets
  `item["thumbnail"] = thumbnail`, and includes those bytes in the `input_digest`
  hash — but neither real adapter's `_build_payload` ever reads `item["thumbnail"]`.
- Files: `src/diskarchiver/vision/classify.py:192-199`,
  `src/diskarchiver/llm/adapters/openai_compat.py:115-134`,
  `src/diskarchiver/llm/adapters/ollama_native.py:109` (`_build_payload` methods —
  neither references `item["thumbnail"]` or `item.get("thumbnail")`)
- Impact: if `[vision].enabled = true` is turned on and a vision-capable model is
  installed, every "vision-assisted" verdict is silently a **text-only, metadata-only**
  guess — the model never actually sees the image. The verdict is tagged as vision-derived
  provenance while carrying no visual evidence. `[vision].enabled` defaults `false` so this
  is currently dormant, but it is a real, documented (03-VERIFICATION.md WR-04), unfixed
  defect that must be closed before FR-C6 is trusted.
- Fix approach: add multipart/base64 image content to the adapter request payload
  (OpenAI-compatible `image_url` content block or Ollama's `images` field) sourced from
  `item["thumbnail"]`, gated by `Capabilities.vision`; add a live-adapter unit test that
  asserts the built payload contains the thumbnail bytes.

**Pilot labelled-id parsing has no error handling (WR-06):**
- Issue: `classify/pilot.py::_decode_id` calls `bytes.fromhex(hex_part)` on the `id` field
  of a user-supplied labelled-slice JSON record with no try/except; a malformed hex string
  raises an uncaught `ValueError` that propagates out of the `pilot --labelled` CLI command
  as a raw traceback instead of a `click.ClickException`.
- Files: `src/diskarchiver/classify/pilot.py:93-96`, `src/diskarchiver/commands/pilot.py`
  (`_load_labelled` validates `id`/`stage` presence but not hex well-formedness)
- Impact: low materiality (only affects the optional hand-labelled pilot path, which the
  label-free M2 gate reframing — todo `2026-07-09-run-m2-pilot-as-label-free-gate` — is
  actively moving away from as a required step) but produces a confusing user-facing crash
  instead of an actionable error message.
- Fix approach: wrap the `bytes.fromhex` call in `_load_labelled` or `_decode_id`, re-raise
  as `click.ClickException(f"invalid hex id {item_id!r} in labelled record")`.

**Tier-1 rule coverage is empirically near-zero on recovered/context-less corpora:**
- Issue: FR-C2 targets ≥80% Tier-1 (deterministic rule) coverage, but the live dry-run
  against the real ADATA corpus (65,380 objects, mostly PhotoRec-recovered files with no
  original path/filename context) measured **Tier-1 coverage = 0.0% (0/64,903)** — every
  placement had to fall through to Tier-2 LLM classification.
- Files: `src/diskarchiver/classify/placement_rules.py` (path/filename-token rules — have
  no signal when paths are `Recovered/recup_dir.34/f931951718_pid_0.ts`),
  `src/diskarchiver/classify/coverage.py` (`tier1_coverage`)
- Impact: for drives dominated by data-recovery-tool output (a realistic scenario for the
  "failing/marginal media" this tool targets — see memory `adata-example-corpus-state`),
  the FR-C2 coverage bar is structurally unreachable no matter how good the rule packs
  get, since there is no path/filename signal to rule against. This shifts the entire
  classification burden — and wall-clock budget (NFR-7) — onto Tier-2, which is far slower
  and was exactly the scenario the M2 label-free-gate reframing (todo
  `2026-07-09-run-m2-pilot-as-label-free-gate`) was written to accommodate.
- Fix approach: no code fix needed per se — this is a corpus-shape reality, not a rule bug.
  Track FR-C2 as measured-not-guaranteed per corpus, and lean on the already-planned
  label-free signals (NFR-7 throughput, D3-12 taxonomy fit / review-queue size,
  `rule_agreement.py`) rather than a fixed 80% Tier-1 target for recovery-heavy drives.

**Platform adapters for Linux/Windows are fully stubbed:**
- Issue: every `Platform` method (`volume_identity`, `mount_source_readonly`,
  `query_smart`, `read_birthtime`) raises `NotImplementedError` on both non-macOS adapters.
- Files: `src/diskarchiver/platform/linux.py` (4 methods), `src/diskarchiver/platform/windows.py`
  (4 methods)
- Impact: none today — this is intentional per DD-11/NFR-12 ("structurally present,
  macOS primary in v1") — but any code path that instantiates these adapters on a
  non-macOS host will crash immediately, and there is no CI coverage exercising the
  Linux/Windows branch beyond import/instantiation.
- Fix approach: no action required for v1 scope; when M6/NFR-12 parity work starts,
  implement against `platform/macos.py` as the reference implementation and reuse
  `tests/unit/test_platform.py`'s structure for parity tests.

**`disposition/rules.py` was O(files²) per directory until a recent fix — regression risk:**
- Issue: `compose_object_dispositions` used to rebuild the full sibling filename list and
  recompute `classify_directory` once per member file inside large flat directories,
  causing tens of billions of operations on real 19k-file recovery directories (44 min,
  no completion, killed). Fixed by per-directory memoization (`39bf1a2`).
- Files: `src/diskarchiver/disposition/rules.py` (`compose_object_dispositions`,
  `sighting_verdict`, `classify_directory`)
- Impact: the fix is in place and covered by `tests/integration/test_scale_bench.py`-style
  benchmarks per the quick-task summary, but this is exactly the kind of hotspot that
  regresses silently if a future change reintroduces a per-file recomputation inside the
  per-directory loop — the corpus scale envelope (≤50M files, NFR-2) makes any
  reintroduced O(n²) directory-local cost catastrophic again.
- Fix approach: none needed now; when touching `rules.py`, re-run the ADATA-scale bench
  (or `tests/integration/test_scale_bench.py`) before merging, not just unit tests.

## Known Bugs

**Health-halted scans are not resumable — force a full re-hash on retry:**
- Symptoms: after a drive-health monitor trip (e.g. a >300s single-read hang on a bad
  sector), the scan's generation is marked `halted-health`. Re-running `scan <slug>`
  opens a brand-new generation rather than continuing the halted one, because the resume
  query only matches `status IN ('running', 'interrupted')`.
- Files: `src/diskarchiver/commands/scan.py` (resume-eligible status query),
  `src/diskarchiver/scan/pipeline.py`
- Trigger: any health-monitor halt mid-scan on a marginal/failing drive, then a plain
  `scan <slug>` re-run.
- Workaround: none currently — a full re-hash of everything already captured is the only
  path forward today. Hit live on the ADATA drive: halted after 80,362 files / 523 GB
  hashed on an 11.8 GB junk over-carve file; a naive retry would re-hash the full 523 GB
  (~2.5h) instead of resuming the small remaining tail. Tracked as pending todo
  `2026-07-08-health-halted-scan-should-be-resumable-not-full-re-hash.md`.

## Security Considerations

**Local-only LLM guard — recently hardened, worth re-auditing on any adapter change:**
- Risk: the Tier-2 provider factory must reject any non-loopback endpoint (DD-12/V9 — no
  cloud LLM, ever). A prior version of `_LOCAL_HOSTS` in the factory guard included
  `0.0.0.0` (the wildcard/unspecified address, not actually loopback), which was
  inconsistent with both real adapters' independently-stricter checks and was fixed in
  commit `9fe9069` (WR-01, verified in `03-VERIFICATION.md`).
- Files: `src/diskarchiver/llm/__init__.py` (`_LOCAL_HOSTS = frozenset({"localhost",
  "127.0.0.1", "::1"})`, `_assert_local`), `src/diskarchiver/llm/adapters/openai_compat.py`
  (`_require_local`), `src/diskarchiver/llm/adapters/ollama_native.py`
- Current mitigation: three independent enforcement points (factory + both adapter
  constructors) now agree on the same strict loopback set; a regression test
  (`test_get_provider_rejects_wildcard_0_0_0_0`) locks this in.
- Recommendations: any future adapter (a third provider type) must be added with the same
  `_require_local`-style constructor guard, not just factory-level — the factory guard
  alone is not sufficient defense-in-depth if an adapter is ever constructed directly by
  test/debug code.

**Sensitive-material detector (`disposition/sensitive.py`) never surfaces raw secret bytes:**
- Risk: cryptocurrency wallets, seed phrases, private keys, and credential material must
  never be silently skipped (G1) NOR leaked into logs/DB in their raw form.
- Files: `src/diskarchiver/disposition/sensitive.py` (373 lines: filename/path/magic/
  content-sniff layers — regex, extension-vault JSON, entropy, BIP-39, Monero wordlists)
- Current mitigation: `SensitiveHit` carries only `rule_id`/`layer`/coarse `confidence`,
  never the matched bytes; the module logger emits only `rule_id`+`path` at debug level;
  every layer degrades to `None` on error rather than raising (a broad `except Exception`
  at `sensitive.py:339` is explicitly commented as intentional defence-in-depth, "a layer
  bug must never abort the pass," D2-06); size-ceiling and type gates bound how much of a
  file is ever read.
- Recommendations: this is a well-reasoned design already; the main residual risk is
  correctness of the wordlist-based BIP-39/Monero detectors against edge cases (partial
  phrases, non-English wordlists) — track any false negatives found in real drive scans
  as G1-critical bugs, not ordinary bugs, given a false negative here means permanent fund
  loss.

**Broad exception handlers exist at 10 call sites — mostly intentional, worth periodic review:**
- Risk: overly broad `except Exception`/`except BaseException`/bare `except:` can mask
  real bugs as no-ops, especially in a tool whose core promise is a machine-checkable
  completeness proof (G1) — a silently-swallowed exception in the wrong place could create
  an unaccounted-for gap.
- Files: `src/diskarchiver/snapshot.py:141` (`except BaseException`),
  `src/diskarchiver/disposition/sensitive.py:339` (explicitly commented, D2-06),
  `src/diskarchiver/catalog/writer.py:133` (re-raised via `close()`/`submit()`, not
  swallowed), `src/diskarchiver/scan/signals.py:184,193,215`,
  `src/diskarchiver/commands/ingest.py:228,291`, `src/diskarchiver/commands/capture.py:214`,
  `src/diskarchiver/commands/scan.py:174`
- Current mitigation: the ones inspected are annotated with a rationale in-line (e.g.
  "destination catalog-write failure → fail-resumable", "never revert the committed
  advance (D2-21)") suggesting deliberate fail-safe design rather than debt.
- Recommendations: no immediate action; when adding a new broad `except`, follow the
  existing convention of an inline comment naming which design decision (D-code) it
  implements, so a future auditor can distinguish intentional fail-safes from silently
  swallowed bugs.

## Performance Bottlenecks

**Disposition compose was O(files²) per directory — fixed, but scale-fragile by nature:**
- Problem: see Tech Debt above (`disposition/rules.py`). Already fixed in `39bf1a2`
  (per-directory memoization); flagged here because the underlying data shape (drives
  with 19k+ files in one flat directory, common in PhotoRec/data-recovery output) makes
  this exact class of bug easy to reintroduce.
- Files: `src/diskarchiver/disposition/rules.py`
- Cause: recomputing a pure per-directory function (`classify_directory`) once per member
  file instead of once per directory.
- Improvement path: already applied; guard with a scale benchmark in CI/pre-merge for any
  future change to `rules.py`.

**No pre-scan survey — large/irrelevant trees discovered only by hashing them first:**
- Problem: `scan --exclude PATTERN` requires the user to already know what to exclude;
  there is no cheap metadata-only pass to discover large subtrees (e.g. a 9k-file
  `.bitcoin` node, 145 GB of `.dmg` images) before committing to a full byte-hashing pass.
- Files: `src/diskarchiver/commands/scan.py`, `src/diskarchiver/scan/walk.py`,
  `src/diskarchiver/scan/exclude.py`
- Cause: missing feature, not a bug — tracked as pending todo
  `2026-07-08-pre-scan-survey-to-flag-large-dirs-and-files-for-exclusion.md`.
- Improvement path: add a `--survey`/`--dry-run` metadata-only walk (stat only, no BLAKE3)
  that reports largest subtrees/files and optionally emits ready-to-paste `--exclude`
  patterns, per the todo's design notes.

## Fragile Areas

**Single-writer SQLite catalog — correctness depends on the one-writer invariant holding:**
- Files: `src/diskarchiver/catalog/writer.py`, `src/diskarchiver/catalog/db.py`
- Why fragile: SQLite permits exactly one writer globally even in WAL mode; the entire
  concurrency model funnels every producer (N concurrent drive pipelines) through a
  single `CatalogWriter` thread with a bounded queue, batching commits at 500 rows or 5s.
  Any code path that opens a second write connection directly (bypassing `CatalogWriter`)
  would silently reintroduce `SQLITE_BUSY`/corruption risk under concurrency; the module
  docstring is explicit that "no second write connection is ever opened."
- Safe modification: any new command/pipeline that needs to write must route through the
  existing `CatalogWriter` instance, never open its own write-mode connection.
- Test coverage: `tests/chaos/test_kill9_cas_write.py`, `tests/chaos/test_kill9_resume.py`,
  `tests/chaos/test_kill9_snapshot.py`, `tests/integration/test_writer_failure.py` exercise
  crash/resume paths; no test currently asserts a *second* writer connection is rejected
  or detected at runtime (relies entirely on code discipline, not a guard).

**Ambiguous multi-tree object placement depends on deterministic SQL row ordering:**
- Files: `src/diskarchiver/classify/tree_verdict.py` (`propagate`)
- Why fragile: an object that belongs to more than one "skip tree" needs a single,
  reproducible governing verdict across re-runs (FR-C5 idempotency). This was previously
  non-deterministic (WR-05, fixed in `ff7fd31`) because the sightings scan relied on
  unordered SQLite iteration order; it now uses an explicit `ORDER BY hash,
  tree_instance_id` plus an in-Python "keep the lowest tree id" reduction.
- Safe modification: any change to the sightings query in `propagate` must preserve the
  explicit `ORDER BY` — removing it silently reintroduces non-determinism that only shows
  up on re-runs against objects with >1 governing tree, which may not appear in small test
  fixtures.
- Test coverage: `tests/unit/test_tree_verdict_propagation.py` including
  `test_multi_tree_member_confidence_is_deterministic` locks this in.

**Placement-rule path-token matching previously false-matched on substrings:**
- Files: `src/diskarchiver/classify/placement_rules.py` (`classify_object`,
  `_PATH_DOC_TOKENS`)
- Why fragile: token matching against path components (e.g. `"tax"`) previously matched
  as an unbounded substring, so `"taxonomy"` or `"syntax"` false-triggered the tax-document
  rule (WR-02, fixed in `bfcd68a` — now matches whole path segments only, with plural forms
  like `"invoices"` explicitly enumerated where needed to preserve legitimate routes).
- Safe modification: any new token added to `_PATH_DOC_TOKENS` (or sibling token sets)
  must consider whether a plural/compound form should also be enumerated, since matching
  is now segment-exact, not substring/prefix.
- Test coverage: `test_path_token_matches_whole_segment_not_substring` in
  `tests/unit/test_placement_rules.py`.

## Scaling Limits

**Design envelope is explicit and bounded, but Tier-2 throughput is the practical ceiling:**
- Current capacity: SPEC's stated scale envelope is ≤50 drives, ≤100 TB raw, ≤50M raw
  files, ≤20M unique objects, with 2x design margin (NFR-2); scanning is I/O-bound at
  roughly USB2 speeds (~30 MB/s).
- Limit: because Tier-1 rule coverage can be near-zero on recovery-heavy corpora (see Tech
  Debt above), the practical bottleneck shifts to Tier-2 LLM throughput — NFR-7 sets a
  ~336h (2-week) wall-clock ceiling for full-corpus classification, validated only via a
  mock-provider estimator so far (deferred human item, see `03-VERIFICATION.md`). A
  300-object live dry-run took ~18 minutes on a local Qwen2.5-14B-4bit MLX endpoint —
  extrapolated naively, a corpus the size of the measured ADATA drive (~65k objects, almost
  entirely Tier-2-bound) would be well outside a comfortable wall-clock budget without a
  faster model/hardware or higher Tier-1 coverage.
- Scaling path: `src/diskarchiver/llm/batch.py` batches requests against the probed
  context window (`max_context`); `src/diskarchiver/llm/estimate.py` projects wall-clock
  from measured `tokens_per_sec`. The main scaling levers are model choice/hardware
  (outside this codebase's control) and improving Tier-1 rule coverage for recovery-style
  corpora (see Tech Debt above) to shrink the Tier-2 remainder.

## Dependencies at Risk

**`pyarrow` (optional parquet export) — never installed or verified:**
- Risk: not a supply-chain risk per se — it is deliberately NOT added to
  `pyproject.toml`/`uv.lock` yet. `export --format parquet` raises a clean
  `click.ClickException` pointing at JSON/CSV when pyarrow is absent, rather than a raw
  `ImportError`.
- Impact: parquet export (FR-Q5 optional path) is unavailable until a human runs the
  package-legitimacy verification and explicitly adds `pyarrow` under an optional extra
  (see `.planning/phases/03-classification-m2/deferred-items.md`, "03-09 Task 2").
- Migration plan: none needed — this is an intentionally deferred optional dependency, not
  a dependency that needs replacing.

**Real LLM endpoints (MLX / Ollama) are dev/runtime infrastructure, not pinned dependencies:**
- Risk: `src/diskarchiver/llm/adapters/openai_compat.py` and `ollama_native.py` talk to
  whatever model is configured; the actual model tags shipped in code/docs are explicitly
  `[ASSUMED-...]` placeholders pending human verification against the model's official
  card (per `deferred-items.md`, 03-06/03-08).
- Impact: NFR-7 (compute ceiling) and NFR-11 (two-adapter parity) are validated only
  against the deterministic `MockProvider`; both `test_two_adapter_parity.py` (a
  `@pytest.mark.slow` test) and the live pilot gate remain deferred human-verification
  items until real endpoints are stood up per memory `mlx-endpoint-setup`.
- Migration plan: not applicable — this is the intended local-only design (DD-12); the
  risk is entirely in "has this been run against a real model yet," tracked explicitly in
  `.planning/phases/03-classification-m2/03-HUMAN-UAT.md` and `deferred-items.md`.

## Missing Critical Features

**Tier-2 coverage/quality reporting is Tier-1-only:**
- Problem: `classify --coverage` and `taxonomy_fit_report` query `tier='rule'` placements
  only; Tier-2 LLM placements (`tier='llm'`) are completely invisible to the existing
  coverage report. After a real dry-run placed 300 objects via the LLM, `--coverage` still
  reported `0.0% (0/64903)` because those rows are `tier='llm'`.
- Blocks: the label-free M2 gate (todo `2026-07-09-run-m2-pilot-as-label-free-gate`) needs
  auto-placement rate, review-queue size, and per-bucket Tier-2 volume — none of which can
  currently be read from any existing report. Tracked as pending todo
  `2026-07-09-coverage-report-is-tier1-only-add-tier2-placement-metrics.md`.
  Files: `src/diskarchiver/classify/coverage.py`, `src/diskarchiver/commands/classify.py`.

**No explicit re-downloadable/regenerable disposition rule for large regenerable payloads:**
- Problem: the guiding "if it can be obtained again, discard-eligible; if user-generated,
  keep" principle is applied ad hoc (via manual `scan --exclude`) but not encoded as a
  first-class skip-reason or rule pack — e.g. a full Bitcoin blockchain node (~9k block
  files) has no clean `SKIP_REASONS` bucket (not `application`/`cache`/`empty`/
  `installer`/`junk`/`os`) and must be manually excluded per drive.
- Blocks: consistent, auditable disposition of regenerable bulk data across drives without
  per-drive manual intervention. Tracked as pending todo
  `2026-07-09-encode-keep-discard-principle-re-downloadable-skip-user-gene.md`.
  Files: `src/diskarchiver/disposition/rules.py`, `src/diskarchiver/llm/schema.py`
  (`SKIP_REASONS`), `src/diskarchiver/llm/prompt.py`, `SPEC.md` (FR-C9).

**`openai_compat` adapter has no automatic `max_context` detection:**
- Problem: `max_context` is read from config only (`int(cfg.get("max_context", 0) or 0)`);
  when absent, the Tier-2 batch packer aborts the entire run with a cryptic error
  ("cannot pack Tier-2 batches against an un-probed context window ... probe the provider
  first") rather than either auto-detecting it from the endpoint or naming the exact
  config fix. Hit live during the dry-run; worked around by manually adding
  `max_context = 32768` to `diskarchiver.toml`.
- Blocks: first-run UX for anyone standing up a local endpoint per the documented MLX
  setup without already knowing to add `max_context`. Tracked as pending todo
  `2026-07-09-openai-compat-adapter-should-auto-detect-max-context.md`.
  Files: `src/diskarchiver/llm/adapters/openai_compat.py:110,147`,
  `src/diskarchiver/llm/batch.py:85`.

## Test Coverage Gaps

**Live-endpoint-dependent behavior only verified against the deterministic mock:**
- What's not tested (in CI / non-`slow` runs): NFR-7 wall-clock ceiling under real model
  throughput, NFR-11 two-adapter parity (OpenAI-compatible vs. native Ollama) on identical
  input, and any live vision-model behavior (FR-C6).
- Files: `tests/integration/test_two_adapter_parity.py` (`@pytest.mark.slow`, skips cleanly
  with no reachable endpoint), `tests/integration/test_pilot_bars.py`
  (`test_pilot_against_real_endpoint_is_the_m2_gate_artifact`, same skip pattern),
  `tests/integration/test_vision_classify.py`
- Risk: all Tier-2/vision logic is exercised end-to-end only against `MockProvider`
  (`src/diskarchiver/llm/adapters/mock.py`); real-adapter request/response shape drift
  (e.g. a model server changing its JSON-schema enforcement behavior) would not be caught
  until a human runs the slow suite against a live endpoint.
- Priority: Medium — by design (DD-12 local-only, no CI-reachable LLM), but worth ensuring
  the slow suite is actually re-run by a human after any adapter change, not just skipped
  silently in day-to-day development.

**No test asserts the single-writer SQLite invariant is enforced at runtime:**
- What's not tested: whether opening a second write-mode connection to the catalog (a
  programmer error, not a user action) is detected/rejected, versus just documented as "never
  do this" in the `CatalogWriter` docstring.
- Files: `src/diskarchiver/catalog/writer.py`, `src/diskarchiver/catalog/db.py`
- Risk: relies entirely on code discipline; a future contributor adding a new command that
  opens its own write connection (instead of routing through `CatalogWriter`) would not be
  caught by any existing test until it caused a `SQLITE_BUSY` failure or silent corruption
  under real concurrency.
- Priority: Low — the pattern is simple and consistently followed today (verified by
  grep: no second write-mode `sqlite3.connect` call outside `catalog/db.py`), but the gap
  is real.

**BIP-39 / Monero wordlist detectors have no adversarial/edge-case corpus beyond fixtures:**
- What's not tested: partial seed phrases, non-English BIP-39 wordlists, phrases split
  across multiple files/streams, or phrases embedded in otherwise-binary data beyond what
  `tests/fixtures/sensitive_corpus.py` and `tests/unit/test_sensitive.py` cover.
- Files: `src/diskarchiver/disposition/sensitive.py` (bip39/monero layers),
  `src/diskarchiver/disposition/wordlists/bip39_english.py`,
  `src/diskarchiver/disposition/wordlists/monero_english.py`,
  `tests/unit/test_sensitive.py` (543 lines — the largest test file in the suite),
  `tests/fixtures/sensitive_corpus.py`
- Risk: given the G1-critical nature of this detector (a false negative here is permanent
  fund/secret loss), any real-world seed-phrase encoding not represented in the fixture
  corpus (e.g. non-English wordlists, unusual delimiters, phrases split across a directory
  of small files) would silently pass through undetected.
- Priority: High — flag any real-drive false negative found here as a G1-severity bug,
  not a routine test-coverage gap; consider periodically expanding the fixture corpus with
  real-world-shaped (but synthetic) edge cases as drives are processed.

---

*Concerns audit: 2026-07-09*
