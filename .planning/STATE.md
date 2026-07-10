---
gsd_state_version: 1.0
milestone: v1.0
milestone_name: milestone
status: executing
stopped_at: "Verification reset 2026-07-10 (quick 260710-k1r): all prior completion/verification claims VOID; Catalogue promoted to its own layer L2 → clean 13-layer renumber. Next = L1 Scan re-verification, then L2 Catalogue."
last_updated: "2026-07-10"
last_activity: "2026-07-10 -- Completed quick 260710-mcr: register is now interactive by default (new read-only Platform.list_volumes() seam + numbered picker; explicit-path form kept as scripting escape). Touches L1 (unverified inventory). Prior: quick 260710-k1r VERIFICATION RESET (all completion claims voided; L2 Catalogue inserted; 13-layer renumber; ADATA test data slated for deletion). Next = L1 Scan re-verification, then plan L2 Catalogue."
progress:
  total_phases: 13
  completed_phases: 0
  total_plans: 0
  completed_plans: 0
  percent: 0
---

# Project State

## Project Reference

See: .planning/PROJECT.md (updated 2026-07-06)

**Core value:** Completeness with proof (G1) — no source drive retired without a machine-checkable proof that every file is hash-verified in the archive or covered by a reviewed exclusion.
**Current focus:** Verification reset 2026-07-10 (quick 260710-k1r) — all prior completion/verification claims VOID and Catalogue promoted to its own layer L2, renumbering the pipeline to 13 layers (L1 Scan → L2 Catalogue → … → L13 Photos). Executed Phases 1–3 are UNVERIFIED inventory, not progress. Next up: re-verify L1 Scan from scratch, then plan L2 Catalogue.

## Current Position

Layer: L1 Scan re-verification, then L2 Catalogue (new) — verification restarted from scratch 2026-07-10. *(Structure, all unverified: L1 Scan → L2 Catalogue → L3 Unit lock-in → L4 Select → L5 Dedup → L6 Ingest/CAS → L7 Classify-rules → L8 Classify-LLM → L9 Plan → L10 Materialize → L11 Verify+Retire → L12 Living Archive → L13 Photos (stretch).)*
Reset note: prior Phase 1–3 code is UNVERIFIED inventory — nothing is complete. All prior verification/completion claims (including L1 scan and the old Classify layers) were VOIDED by the 2026-07-10 verification reset (quick 260710-k1r). The label-free M2 gate machinery (quick 260709-n2p: NFR-7 projection + FR-C2 coverage + taxonomy-fit + structural zero-unreviewed-skip + rule-agreement on the decidable SELECTION subset) still exists as code but must be re-run from scratch under the new L7/L8 gates against L6's CAS keep-set; the live label-free gate run (NFR-7), two-adapter parity (NFR-11), optional FR-C6 vision (+ open WR-04 image-transport fix) and pyarrow/parquet remain outstanding and require a real localhost-only LLM runtime. See 03-HUMAN-UAT.md / deferred-items.md.
Last activity: 2026-07-10 -- Completed quick 260710-mcr: `register` made interactive-by-default — a new read-only `Platform.list_volumes()` seam (macOS `/Volumes` enumeration; Linux/Windows stubs) drives a numbered drive picker when no path is given, with the explicit `register <path> "<desc>"` form kept as the scripting escape. Touches L1 code (unverified inventory). Prior: 2026-07-10 -- quick 260710-k1r VERIFICATION RESET — all prior completion/verification claims voided; Catalogue promoted to its own layer L2, renumbering the pipeline to 13 layers (L1 Scan → L2 Catalogue → … → L13 Photos); ADATA-derived test data slated for deletion, verification restarts from scratch. Earlier: 260710-rpl pipeline-layer restructure; 260709-n2p label-free M2 gate; 260709-k2o "disposition"→"selection" rename.

Progress: [ ] 0% — verification reset 2026-07-10 (quick 260710-k1r); 0/13 layers verified

## Performance Metrics

**Velocity:**

- Total plans completed: 12
- Average duration: ~40 min
- Total execution time: ~0.7 hours

**By Phase:**

| Phase | Plans | Total | Avg/Plan |
|-------|-------|-------|----------|
| 01 walking-skeleton | 1/7 | ~40 min | ~40 min |
| 01 | 11 | - | - |

**Recent Trend:**

- Last 5 plans: —
- Trend: —

*Updated after each plan completion*
| Phase 01 P01-02 | ~20min | 2 tasks | 13 files |
| Phase 01 P01-03 | ~6min | 2 tasks | 6 files |
| Phase 01 P01-04 | ~15min | 2 tasks | 9 files |
| Phase 01 P01-05 | ~20min | 2 tasks | 4 files |
| Phase 01 P01-06 | ~25min | 2 tasks | 9 files |
| Phase 01 P01-07 | ~20min | 3 tasks | 7 files |
| Phase 03 P01 | ~15min | 2 tasks | 3 files |
| Phase 03 P02 | ~30min | 2 tasks | 5 files |
| Phase 03 P04 | ~35min | 4 tasks | 13 files |
| Phase 03 P03 | ~35min | 3 tasks | 7 files |
| Phase 03 P05 | ~55min | 3 tasks | 11 files |
| Phase 3 P07 | ~50min | 2 tasks | 7 files |
| Phase 03 P09 | ~25min | 3 tasks | 4 files |

## Accumulated Context

### Decisions

Decisions are logged in PROJECT.md Key Decisions table (DD-1..DD-12).
Recent decisions affecting current work:

- 2026-07-10 (quick 260710-k1r) VERIFICATION RESET — all prior completion/verification claims voided, including L1 (only scan exercised; catalog contents never validated) and the old Classify 'Done, provisional'; executed Phases 1–3 are UNVERIFIED inventory, not progress.
- ADATA-derived test data will be DELETED; verification restarts from scratch.
- The catalog-contents gap (the SQLite catalog lacks what downstream stages need — kind-vocab mismatch + EXIF on only ~1,418/89,426 rows) seeded the new **L2 Catalogue** layer (enrichment + validation gate).
- Roadmap: ~~Phases follow SPEC §15 milestone spine 1:1 (M0→M6); each phase is an end-to-end vertical MVP slice with its own gate~~ **SUPERSEDED 2026-07-10 (quick 260710-rpl):** pipeline-stage layers L1–L12, each gated on corpus-wide stage completion; M0→L1, M1→L3/L4/L5, M2→L6/L7, M3→L8/L9, M4→L12 (stretch), M5→L10, M6→L11; L2 Unit lock-in is net-new (FR-U1, outermost lock wins, FR-F2 companions = micro-units).
- Phase 1 (M0): SQLite catalog (DD-1), BLAKE3-256 (DD-4), copy-never-move / sources read-only (DD-5, NFR-1) are foundational and constrain all later work.
- Plan 01-01: catalog uses UNIQUE(drive_id, path) (R-OQ1), full §10 files columns created now with M0-vs-M1 labels (R-OQ2); one dedicated writer thread (Pattern 1); db.connect uses check_same_thread=False so that single writer owns the write connection.
- Plan 01-01: files.tree_instance_id FK to tree_instances omitted in M0 (parent table arrives Phase 2); hw_serial best-effort/NULL from diskutil (device serial via IOKit/smartctl deferred).
- [Phase ?]: Plan 01-03: fs_signature is canonical 4-part fstype|label|hw_serial|capacity; register stores it so propose_match matches no-UUID media.
- [Phase ?]: Plan 01-03: capacity contradiction uses 10% relative tolerance (absorbs GB-vs-GiB); UUID/fs_type mismatches exact; attach interactive unless --confirm; contradictions never overwrite the binding.
- [Phase ?]: Plan 01-04: --accept-risk waiver is event-only (attach event detail + accept-risk event); scan reads the latest attach event — session-scoped, fresh attach re-arms (D-10), no schema change.
- [Phase ?]: Plan 01-04: SMART prefail gates the SCAN not the attach; attach warns+flags device suspect; unavailable never healthy (G-13); optical profile latency-only so correctable retries never trip (Pitfall 6).
- [Phase ?]: Plan 01-05: text-encoding + selective EXIF stored in files.exif JSON grab-bag (no dedicated M0 column, R-OQ2); container flag derived from magic-byte kind==archive, never the extension.
- [Phase ?]: Plan 01-06: catalog-as-checkpoint resume (D-13/D-14) — incomplete generation is continued (skip finished paths for the current scan_id, R-OQ1); a completed drive opens a NEW scans row and re-hashes fully (no silent no-op, no --rescan flag).
- [Phase ?]: Plan 01-06: NFR-1 proven via static write-open audit + runtime source-unchanged probe; sleep-inhibit is a Platform capability (macOS caffeinate -dims -w pid) with a no-op default (NFR-9).
- [Phase ?]: Plan 01-07: FR-R2 dual-write (events row + JSONL line) inside the mutating transaction; JSONL sink derived from the catalog file, appended before commit so a logging failure aborts the op (no audit gap, T-07-01).
- [Phase ?]: Plan 01-07: status has two views (fleet + per-drive) as plain table or --json with an always-shown HEALTH column and a suspect/unwaived-read-error banner (D-08); all reads via a read-only WAL connection (T-07-03).
- [Phase ?]: Plan 03-01: categories.yaml ported to categories.toml (D2-22/A4), loads via load_rule_pack('categories') version=1 + content_hash zero-dep; YAML null tier1 destinations become empty-string route-to-Tier-2.
- [Phase ?]: Plan 03-01: built tests/fixtures/catalog_m1.py build_m1_catalog(path) + m1_catalog conftest fixture — deterministic catalog-side M1 corpus (14 objects, cross-drive dupes, sensitive object, backup:time-machine tree) for Phase-3 Tier-1/LLM unit tests, no real model/drive.
- [Phase ?]: 03-02: Tier-1 placement engine mirrors disposition/rules.py — closed NINE_BUCKETS guard, kind→bucket + Pitfall-7 path-signal doc rules, idempotent DELETE-then-UPSERT via single CatalogWriter; FR-Q4 provenance is read-only catalog aggregation
- [Phase 3]: 03-04: NEW llm/ provider layer (NFR-11) — one config-selected Provider protocol (get_provider factory + local-only host guard, no if-model== branch); single FR-C4 schema source → pure to_gbnf/to_json_schema + zero-dep flat validator; prompt_version = stage tag + BLAKE3 over the rendered instruction block (stable across items, Pitfall 5); fenced untrusted-data block proven unsteerable (OWASP LLM01); parse→repair→single→review retry ladder reuses input_digest (never drops/duplicates); [llm]/[classify] TOML tables wired via the existing _overlay loader. Zero new deps, mock-verified.
- [Phase ?]: 03-03: classify verb (Tier-1 run + --coverage); FR-C2 coverage harness measures placed/keep vs the >=80% bar; D3-12 taxonomy-fit flags top-level-only placements as needs_review with second-level folders parsed from taxonomy.md (never invented, D3-13); taxonomy v1 frozen against fixture, real >=80% check deferred to end-of-phase.
- [Phase ?]: Plan 03-05: Tier-2 orchestration (classify --tier2) — D3-04 upstream filter + Q-18 packer feed the provider; ambiguous trees dispositioned metadata-only (FR-C9) and propagated by REUSED rules.KEEP_DOMINANCE_SQL (Q-20); kept remainder placed with a first-N-KB CAS excerpt (FR-C3, cas_object_path only); input_digest over the rendered input, per-batch atomic commit (resumable, approve.py pattern), idempotent ON CONFLICT upsert, keep-default + D3-13 needs_review at top-level bucket; tree verdicts keyed by tree_hash with an inert objects backfill for the FK.
- [Phase 3]: 03-06: FR-C8 run estimator (llm/estimate.py) projects objects→tokens→wall-clock at probed tokens/s × retry-overhead and hard-caps oversized runs (enforce_caps/CapExceeded); `estimate` verb reports it (+--json) — makes the NFR-7 336h ceiling MEASURABLE (not validated live). Two real localhost-only adapters — openai_compat (D3-02, /v1/chat/completions + response_format) and ollama_native (D3-03, /api/chat format:-schema, temp 0) — both reject non-loopback hosts at construction (DD-12/V9/T-3-02), pure stdlib urllib (zero new dep), probe tokens/s + a REAL enforces_grammar round-trip check (Pitfall 8, fail-safe False), output handed to validate()+retry ladder (T-3-06). @slow two-adapter parity IT skips cleanly when endpoints absent. Task 2 (runtime/model install) DEFERRED by blocking-human decision "write adapters, defer live install" — NFR-7 live validation + NFR-11 parity live-proof pending a manual user install (see deferred-items.md); FR-C8 marked complete, NFR-7 NOT.
- [Phase ?]: 03-07: pilot scores pipeline output vs gold labels; unreviewed disposition false-skips are the D3-10 gate count (review-routed misses excluded, T-3-04); two D3-11 thresholds calibrated from the reliability curve, not pinned; FR-C7 miner read-only over tier='manual' with human-gated candidate rules
- [Phase ?]: 03-09: FR-Q5 export verb — read-only catalog subset export to JSON/CSV (zero-dep, connect_readonly + _hexit hex hashes + bound stage/tier/status filters, T-3-05), the D3-09 pilot-inspection surface; parquet behind a lazy optional pyarrow import (clean ClickException when absent). Blocking-human pyarrow checkpoint resolved 'write core, defer install' — nothing installed/verified, core stays zero-dep. NFR-1 audit gained a per-line '# nfr1-dest-write:' marker to sanction the user-designated --out write. FR-Q5 complete.

### Pending Todos

[From .planning/todos/pending/ — ideas captured during sessions]

- 2026-07-08 — Pre-scan survey to flag large dirs/files for exclusion (general): metadata-only survey pass before the real scan, surfacing biggest subtrees/files as `--exclude` candidates.
- 2026-07-08 — Health-halted scan should be resumable, not a full re-hash (general): `halted-health` generations aren't resume-eligible, so re-scan re-hashes everything; make them continue from the frontier like `interrupted`.
- 2026-07-09 — openai_compat adapter should auto-detect max_context (general): adapter reads max_context from config only (defaults 0) → cryptic "un-probed context window" abort on first `classify --tier2`. Auto-detect or give a clear "set [llm] max_context" error.
- 2026-07-09 — coverage report is Tier-1-only; add Tier-2 placement metrics (general): `--coverage`/taxonomy-fit query tier='rule' only, so the 300 Tier-2 LLM placements are invisible → the label-free gate's auto-placement-rate / review-queue metrics can't be read. Add a Tier-2 view.
- 2026-07-09 — Encode the keep/discard principle (general): re-downloadable (OS/app/installer/cache/blockchain) → skip-eligible; user-generated (photos/videos/docs) → keep. State in SPEC + skip-reason vocab (gap: bitcoin blocks fit no current reason) + rule packs + Tier-2 prompt.
- 2026-07-09 — Run the M2 pilot as a label-free gate (general): drop hand-labelled gold; gate = NFR-7 projection + FR-C2 coverage + taxonomy-fit + structural zero-unreviewed-skip + rule-agreement scorer on the decidable subset. **[IMPLEMENTED by quick 260709-n2p]**
- 2026-07-10 — Fix Tier-1 placement kind-vocabulary mismatch → 0% coverage (classification): recorded coarse `files.kind` (image/document/audio/video/archive/text/NULL) doesn't intersect `tier1_category_map`'s fine-grained keys (image_raster+exif_camera, image_raw, audio+music_tags, docs_*, archives|disk_images…), so Tier-1 placement places 0 objects → 0% coverage + NFR-7 projected over the whole corpus (661h vs 336h). Compounded by EXIF on only 1,418/89,426 rows. Fix = align scan kinds ↔ rule-pack vocab (+ metadata/EXIF pass); biggest NFR-7 lever, upstream of the LLM. The top M2 blocker.

### Blockers/Concerns

Research items gated to milestones (from research/README.md) that must resolve during their phase:

- Phase 1 (M0): Q-1 drive-health thresholds, Q-23 SMART over USB bridges, Q-31 catalog snapshot mechanism, Q-6/Q-26 throughput tuning.
- Phase 2 (M1): OR-7 sensitive recall, OR-8 Time Machine access, Q-11–Q-14 config seeds, Q-27/Q-28 catalog + multi-volume scaling, Q-34 destination FS choice.
- Phase 3 (M2 gate): OR-6 local model selection + NFR-7 throughput ceiling, Q-2/Q-8/Q-15/Q-16–Q-20 — the largest open cluster; validates before archive work.

## Deferred Items

Items acknowledged and carried forward from previous milestone close:

| Category | Item | Status | Deferred At |
|----------|------|--------|-------------|
| Runtime install / NFR-7 | 03-06 Task 2 — manual localhost install + verify of mlx-lm (OpenAI-compat) and native Ollama + pinned model tags; then run the @slow two-adapter parity IT and validate the NFR-7 336h ceiling with a measured tokens/s. Nothing installed this run (blocking-human "write adapters, defer live install"). See phases/03-classification-m2/deferred-items.md for the 5 steps. | Deferred (manual user run, end-of-phase w/ pilot) | 03-06 |

## Quick Tasks Completed

| Date | Slug | Summary |
|------|------|---------|
| 2026-07-08 | fix-lint-nit | Renamed unused loop var `ext`→`_ext` in tests/unit/test_bundles.py (cleared sole ruff B007; pre-existing since Phase 2). |
| 2026-07-08 | add-scan-exclude-path-exclusion-feature | New `scan --exclude PATTERN` (+ `[scan] exclude` config): excluded subtrees/globs are enumerated & recorded (`files.excluded_reason`, migration 4) but NEVER read/hashed — G1 balance preserved (hash/error/excluded). CLI+config+resume+status+tests; 502✓/1 skip, ruff clean. quick 260708-iw6. |
| 2026-07-08 | graduated-drive-health-retry-storm-detection | `default` health profile now graduated like `optical`: single read >300s = catastrophic trip, else a slow read (>30s) only counts toward a 5-in-a-row retry-storm halt (isolated slow sectors tolerated + recorded, no false-positive halt / no forced --accept-risk). health.py `_observe_default` + config defaults + 15 tests; 505✓/1 skip, ruff clean. quick 260708-lrh. |
| 2026-07-09 | bounded-tier-2-dry-run-disposition-compo | **Complete** (after the ek1 O(n²) fix unblocked it). Added `classify --disposition` + `classify --tier2 --limit N` (kind-stratified) — `d4208ee`. Dry-run ran end-to-end vs live MLX: disposition (64,903 keep, 29s) → tier2 --limit 300 (**300/300 placed**, avg conf 0.72, 176 confident 2nd-level / 124→review, all 8 buckets) → coverage (FR-C2 now real 0/64,903, Tier-1=0% as expected). Proves localhost model + grammar JSON + retry + catalog writes on real data. Caveats: no CAS (metadata-only placement), coverage is Tier-1-only. quick 260709-c73. |
| 2026-07-09 | fix-o-n2-per-directory-hotspot-in-dispos | **Complete.** Memoized the per-directory verdict in `compose_object_dispositions` (O(files²)→O(files)): split `sighting_verdict`, appledouble O(1) on sets, perf-guard test. Verdicts provably unchanged (18 disposition tests + full suite pass; only unrelated Ollama-parity 404 fails). Real corpus: 65,380 objects in **29s** (was 44min, killed) → 64,903 keep / 477 skip:junk. Unblocked the dry-run. commit `39bf1a2`. quick 260709-ek1. |
| 2026-07-09 | ensure-docs-and-gsd-artifacts-up-to-date | **Complete.** Tracked SPEC.md + research/ (authoritative but untracked; `8e1e901`); committed missing PLAN.md for prior quick tasks 260708-iw6/lrh (`525edf8`); gitignored `*.events.jsonl` + removed superseded categories.yaml (`86004d0`). CLAUDE.md Tech-Stack/Conventions/Architecture placeholders deferred to `/gsd-map-codebase` (user decision). quick 260709-frd. |
| 2026-07-09 | rename-disposition-to-selection | **Complete.** Terminology rename "disposition"→"selection" (stage-1 keep/skip) across the visible surface: `git mv` module `disposition/`→`selection/` (history preserved), all symbols/aliases, CLI `--disposition`→`--select`, config key `selection_skip_min_confidence` (old key read as fallback), `SELECTION_SCHEMA`, ~44 SPEC prose sites (FR-C9/DD-2/FR-C4/§8/§10/§11/§15). Three sanctioned byte strings deliberately kept literal `disposition` for FR-C5 idempotency (stored `classifications.stage` token, FR-C4 on-wire `Field("disposition")`, Tier-1 prompt vocab line feeding `disp_pv`) — proven byte-stable by 2 new positive tests + unchanged `test_prompt_version_supersede.py`, so NO prompt_version bump / NO re-run against live ADATA. Commits `dab1443`/`1b5f5aa`/`9b62206`; 515✓/4 skip, ruff clean. quick 260709-k2o. Stored-token migration deferred (separate task). |
| 2026-07-10 | restructure-roadmap-pipeline-layers | **Complete (applied).** Roadmap restructured from walking-skeleton phases to pipeline-stage layers **L1–L12** via proposal→approval: L1 Scan ✓ → L2 **Unit lock-in (NEW, FR-U1)** → L3 Select → L4 Dedup → L5 Ingest/CAS → L6 Classify-rules → L7 Classify-LLM → L8 Plan → L9 Materialize → L10 Verify+Retire → L11 Watch → L12 Photos (stretch). Key decisions: units human-locked before select/dedup, outermost lock wins, FR-F2 companions folded in as micro-units; dedup standalone; FR-F1 demoted M→S/stretch with EXIF-date capture bound to L3's gate; L6/L7 marked Done-provisional (re-run vs L5 keep-set). Applied to ROADMAP.md + PROJECT.md (2 new Key Decisions) + REQUIREMENTS.md (FR-U1 added; traceability remapped to layers; 63M+12S critical path). Proposal + rationale in `.planning/quick/260710-rpl-restructure-roadmap-pipeline-layers/`. quick 260710-rpl. |
| 2026-07-09 | remove-human-labelling-label-free-gate | **Complete (VALIDATED — plan-checked 2 blockers fixed; verifier 7/7 passed).** Product no longer REQUIRES human labelling anywhere; M2 gate rebuilt label-free. Removed gold-set machinery (`Labelled`, `gold_selection`/`gold_category`, `--labelled` flag + refusal, gold scoring). New label-free gate = NFR-7 projection + FR-C2 coverage + taxonomy-fit (placement quality) + `structural_skip_check` (G1 zero-unreviewed-skip) + `score_rule_agreement` (decidable **selection** subset only — placement rule-agreement is structurally empty via `_REMAINDER_SQL`, so placement judged by taxonomy-fit). `calibrate_thresholds` derives `selection_skip_min_confidence` from the selection curve; `placement_min_confidence` pinned to `tier2.DEFAULT_PLACEMENT_MIN_CONFIDENCE` (0.70). KEPT: `needs_review` review-queue + `feedback/miner.py` (the G5 human-review loop is NOT labelling). Sanctioned `disposition` token/FR-C4 wire field untouched (no ADATA re-run). SPEC contract + active gate docs (03-HUMAN-UAT.md/deferred-items.md) synced. Commits `b3a5705`/`cc0890e`/`42c777f`/`95b2e8f`; 518✓/4 skip, ruff clean. quick 260709-n2p. |
| 2026-07-10 | verification-reset-catalogue-layer | **Complete (applied).** VERIFICATION RESET: all prior completion/verification claims VOIDED — including L1 (only scan was exercised; catalog contents never validated) and L6/L7 "Done, provisional"; executed Phases 1–3 reframed as unverified code inventory. New **L2 Catalogue** layer (enrichment + validation gate: kind-vocab ↔ rule-pack reconciliation, full EXIF/metadata pass, catalog-completeness check) inserted after Scan → clean 13-layer renumber (L1 Scan → L2 Catalogue → L3 Units → L4 Select → L5 Dedup → L6 Ingest/CAS → L7/L8 Classify → L9 Plan → L10 Materialize → L11 Verify+Retire → L12 Watch → L13 Photos-stretch). Applied to ROADMAP (13 layers, progress zeroed, Phase-2 inventory restored) + REQUIREMENTS (all boxes unchecked, traceability remapped, 64M+12S=76 fix) + STATE + PROJECT (reset Key Decision; false "M2 ran before M1" rationale corrected) + 3 HUMAN-UAT files superseded. ADATA-derived test data slated for deletion. Commits `d9b7e84`/`4bed733`/`ab2a609`. quick 260710-k1r. |
| 2026-07-10 | register-should-ask-the-user-which-drive | **Complete.** `register` is now interactive by default: with no args it enumerates mounted volumes via a new read-only `Platform.list_volumes()` seam (macOS `/Volumes` scan, boot volume excluded; Linux/Windows `NotImplementedError` stubs) and shows a numbered picker (mount / label / fs / capacity / free / media_kind), then registers the chosen mount through the unchanged `create_drive` core. Explicit `register <path> "<desc>"` preserved as the scripting escape; missing description still prompted and empty still refused (FR-D1). DD-11 honored (no `/Volumes` string in register.py); NFR-1 enumeration is read-only. Commits `4eea956`/`6aefa75`/`0e79c67`; 521✓ / 4 skip / 1 pre-existing NFR-4 scale-bench fail, ruff clean. Touches L1 (unverified inventory). quick 260710-mcr. |

## Session Continuity

Last session: 2026-07-10 — Quick task 260710-k1r: VERIFICATION RESET applied to all planning artifacts — every prior completion/verification claim voided; Catalogue promoted to its own layer L2 → clean 13-layer renumber (L1 Scan → L2 Catalogue → … → L13 Photos). ADATA-derived test data is slated for deletion; verification restarts from scratch.
Stopped at: Reset applied. Next = re-verify L1 Scan from scratch (catalog contents were never validated), then plan the new L2 Catalogue layer (scan-kind ↔ rule-pack vocab reconciliation + full EXIF/metadata pass + catalog-completeness gate) via /gsd-plan-phase or /gsd-discuss-phase; still pending from before: Tier-2 coverage reporting (todo), live label-free M2 gate (now L8's gate), /gsd-map-codebase.
Resume file: None
