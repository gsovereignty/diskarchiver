---
phase: 03-classification-m2
plan: 08
subsystem: vision
tags: [fr-s10, fr-c6, d3-08, thumbnails, vision, nfr-1, localhost-only, coarse-routing, separable-slice]

# Dependency graph
requires:
  - phase: 03-classification-m2
    provides: "03-04 Provider protocol + Capabilities.vision probe flag + get_provider local-only factory + render_prompt/prompt_version + retry ladder (run_batch, tier2_source, SUPERSEDE_ON_PROMPT_CHANGE_SQL); 03-05 Tier-2 write path (classify/tier2 _PLACEMENT_LLM_UPSERT_SQL) + batch.pack_batches + provenance.ranked_dirs + placement_rules.place closed-nine-bucket guard"
  - phase: 02-disposition-ingest-dedup-m1
    provides: "cas/store.cas_object_path (CAS-read idiom); objects.thumb flag (schema_m1); CatalogWriter single-writer discipline; events.emit dual-write"
provides:
  - "vision/thumbnails.py — FR-S10 thumbnail sidecars: CAS bytes → destination staging/thumbs/ via the sanctioned method-style open, sets objects.thumb=1 through the single writer; cheap-first exiftool→sips→ffmpeg extractor ladder with an injectable seam; gated by [vision].enabled (default off)"
  - "vision/classify.py — FR-C6 coarse vision routing of EXIF-less images via the SAME NFR-11 Provider, gated by the caps.vision probe (clean no-op when absent); top-level bucket only (needs_review, D3-13); D3-04 forced overrides filtered upstream; idempotent/resumable"
  - "classify --vision mode (commands/classify.py + cli.py) — generate thumbnails then coarse-route; no new cli verb"
  - "Config.vision — [vision] TOML table via the existing _overlay loader (default empty ⇒ inert/separable slice)"
affects: [pilot, plan-materialize-m3]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "The vision slice is a fully separable D3-08 add: [vision].enabled defaults off ⇒ inert; a non-vision provider makes routing a clean no-op ⇒ the slice can be dropped with zero effect on the rest of Phase 3"
    - "Thumbnails read ONLY cas_object_path and write ONLY under the destination via the method-style open idiom the static no-source-write audit permits (NFR-1/FR-P5/DD-2); the extractor is an injectable seam so the contract is unit-testable with no external binary"
    - "Vision routing reuses the ONE Provider protocol + llm write path — no second provider abstraction, no if model== branch; the model is reached only via the localhost-only get_provider (no new egress path, T-3-02/DD-12)"
    - "Coarse routing only: a small VLM never assigns a fine 2nd-level label — every vision placement is a top-level-bucket needs_review row (D3-13), below-threshold written coarse not dropped"

key-files:
  created:
    - src/diskarchiver/vision/__init__.py
    - src/diskarchiver/vision/thumbnails.py
    - src/diskarchiver/vision/classify.py
    - tests/unit/test_thumbnails.py
    - tests/integration/test_vision_classify.py
  modified:
    - src/diskarchiver/config.py
    - src/diskarchiver/commands/classify.py
    - src/diskarchiver/cli.py

key-decisions:
  - "Checkpoint (Task 2) resolved 'write code, defer model install — KEEP the slice': all tasks executed as CODE, NOTHING installed/pulled/verified, no new dependency; the vision model tag ships as an [ASSUMED-vision] placeholder never presented as verified"
  - "[vision].enabled defaults OFF so the slice is inert until the user opts in (D3-08 separability); disabling it leaves the rest of Phase 3 untouched"
  - "Vision writes a DISTINCT source (the vision model tag) so vision rows stay auditably separate from text placement rows and never collide on the ON CONFLICT(hash,stage,tier,source) key"
  - "input_digest = BLAKE3(rendered prompt + thumbnail bytes) so the FR-C5 audit captures exactly what the vision model saw (the image, not just text)"

patterns-established:
  - "Pattern: injectable extractor seam (mirrors the CAS hash_fn seam) so a file-I/O path is unit-testable against a spied open with no external binary"
  - "Pattern: separable/de-scopable slice gated by a default-off config flag + a capability-probe no-op — droppable with zero blast radius"

requirements-completed: [FR-S10]

# Metrics
duration: ~40min
completed: 2026-07-08
---

# Phase 3 Plan 08: Vision Slice (FR-S10 thumbnails + FR-C6 coarse routing) Summary

**Delivered the SEPARABLE, DE-SCOPABLE vision slice (D3-08) as code: FR-S10 thumbnail sidecars generated from CAS bytes into the destination (never a source drive, setting `objects.thumb`), and FR-C6 coarse routing of EXIF-less images through the SAME localhost-only NFR-11 Provider — top-level bucket only, every placement a needs_review row. The blocking-human vision-model checkpoint was resolved "write code, defer install, KEEP the slice": nothing was installed, no dependency added, `[vision].enabled` defaults OFF, and the live vision run is deferred to a manual user step.**

## Performance

- **Duration:** ~40 min
- **Completed:** 2026-07-08
- **Tasks:** 2 of 3 executed as code (Task 1 thumbnails, Task 3 vision routing, both TDD: RED test → GREEN feat); Task 2 (vision-model install + OR-5 de-scope decision) deferred by the resolved checkpoint
- **Files modified:** 8 (5 created, 3 modified)

## Accomplishments
- **FR-S10 thumbnail sidecars (Task 1):** `vision/thumbnails.make_thumbnail` reads an object's bytes ONLY via `cas_object_path` (never a source drive) and writes a ~10–30 KB JPEG sidecar under `staging/thumbs/<hex[:2]>/<hex>.jpg` through the sanctioned method-style open idiom (`Path(p).open("wb")` — the static no-source-write audit rejects builtin write-open / `write_bytes`), then flips `objects.thumb=1` through the single `CatalogWriter`. A cheap-first extractor ladder (exiftool `-b -ThumbnailImage/-PreviewImage` → `sips` full-decode → `ffmpeg` `-ss`-before-`-i` keyframe) degrades gracefully — a missing binary or unsupported type is a clean `False`, never an error. The extractor is an injectable seam so the CAS-read/destination-write contract is proven with no external binary.
- **FR-C6 coarse vision routing (Task 3):** `vision/classify.classify_images` routes EXIF-less image candidates via the SAME NFR-11 `Provider` and `llm` write path, gated by the `caps.vision` probe — a non-vision provider is a **clean no-op returning zero** (the separability guarantee). It sends only the destination thumbnail sidecar bytes (not the source, not the full image), validates through the retry ladder, and writes **top-level-bucket-only** rows (coarse routing — a small VLM never gets a fine label; every row is a D3-13 needs_review). Below-threshold verdicts are written coarse, never dropped, never mis-placed. Sensitive + Time-Machine objects are filtered upstream (D3-04, defence-in-depth SQL). A distinct vision-model `source` keeps vision rows auditably separate; `input_digest = BLAKE3(prompt + thumbnail bytes)` + the `ON CONFLICT` upsert + per-object resume make it idempotent/resumable (FR-C5/NFR-2).
- **`classify --vision` mode:** extends `commands/classify.py` (generate thumbnails for the candidate set, then coarse-route) and adds the `--vision` option in `cli.py` — no new CLI verb. Inert with a clean message when `[vision].enabled` is off or the provider is not vision-capable.
- **Config wiring:** `Config.vision` rides the existing single `_overlay` loader (`[vision]` TOML table), default empty ⇒ `enabled` falsey ⇒ the slice is inert and separable.
- **Zero new dependencies:** pure stdlib + existing `blake3`; `pyproject.toml`/`uv.lock` unchanged. exiftool/sips/ffmpeg are the already-declared external binaries in the stack, invoked best-effort.

## Task Commits

Each behaviour-adding task was committed atomically (TDD: test → feat):

1. **Task 1: FR-S10 thumbnail sidecars from CAS** — `09ba5dd` (test) → `db1d4f3` (feat)
2. **Task 2: Verify + pull the vision model + OR-5 de-scope decision** — **DEFERRED** (blocking-human checkpoint resolved "write code, defer install, KEEP the slice"). Nothing installed, pulled, or verified; no dependency added. See `deferred-items.md`.
3. **Task 3: FR-C6 coarse vision classification over thumbnails** — `233945d` (test) → `f238948` (feat)

**Plan metadata:** (this SUMMARY + STATE.md + ROADMAP.md + REQUIREMENTS.md commit)

## Files Created/Modified
- `src/diskarchiver/vision/__init__.py` — vision-slice package doc (separability + localhost-only posture).
- `src/diskarchiver/vision/thumbnails.py` — FR-S10 CAS→sidecar thumbnails + extractor ladder + `[vision].enabled` gate.
- `src/diskarchiver/vision/classify.py` — FR-C6 coarse routing via the shared Provider, gated by `caps.vision`.
- `src/diskarchiver/config.py` — `Config.vision` field + `[vision]` `_overlay` merge branch.
- `src/diskarchiver/commands/classify.py` — `_run_vision` + `--vision` dispatch.
- `src/diskarchiver/cli.py` — `--vision` option wired to `classify`.
- `tests/unit/test_thumbnails.py` — CAS-read/destination-write contract (injected extractor + open spy), disabled-inert, missing-CAS no-op, `@slow` real-binary path (skips cleanly).
- `tests/integration/test_vision_classify.py` — coarse routing + D3-04 exclusion + `vision=False` no-op + idempotency + `classify --help` shows `--vision`.

## Decisions Made
- **Checkpoint resolved "write code, defer install, KEEP the slice":** every task ran as code; the vision model tag is an `[ASSUMED-vision]` placeholder; nothing installed/pulled/verified; no dependency added.
- **`[vision].enabled` defaults OFF** — the slice is inert/separable (D3-08); a non-vision provider additionally makes routing a clean no-op.
- **Distinct vision `source`** (the vision model tag) so vision rows never collide with text placement rows on the `ON CONFLICT(hash,stage,tier,source)` key and stay auditably separate.
- **Coarse routing only** — top-level bucket, no fine 2nd-level label ever (small-VLM unreliability); every vision placement is a D3-13 needs_review row; below-threshold written coarse, never dropped.

## Deviations from Plan

None — the plan executed exactly as written under the resolved checkpoint. Two test-only refinements were made during the GREEN step of my own RED tests: (1) the Task-3 fixture's `files` insert was switched to the canonical `FILE_UPSERT_SQL` column order (the initial hand-rolled insert missed the NOT-NULL `first_scan_id`); (2) a `needs_review` assertion that mistakenly called `coverage.taxonomy_fit_report` (which counts only `tier='rule'` placements, not vision `tier='llm'` rows) was replaced with a direct coarse-bucket assertion (the absent 2nd level IS the D3-13 needs_review signal). Neither changed production behaviour or scope.

## Issues Encountered
None beyond the two RED-test refinements above.

## Threat Model Compliance
- **T-3-03 (Tampering / thumbnails):** `make_thumbnail` reads ONLY `cas_object_path` and writes ONLY under the destination via the sanctioned method-style open; `test_make_thumbnail_reads_cas_writes_sidecar_sets_flag` spies `builtins.open` and asserts the only path read is the CAS object — no source path is ever opened (NFR-1/FR-P5). The static `test_no_source_write` audit stays green.
- **T-3-02 (Information Disclosure / cloud egress):** the vision model is reached ONLY through the localhost-only `get_provider` factory (03-04 guard) — the slice introduces no new network path; a `vision=False` provider writes nothing.
- **T-3-SC (Tampering / vision model tag):** the blocking-human package-legitimacy checkpoint was NOT auto-approved; nothing was installed or pulled; the tag ships as `[ASSUMED-vision]`, never presented as verified.
- **T-3-06 (Tampering / vision output):** output is validated through the retry ladder against `PLACEMENT_SCHEMA`; a validated verdict is reduced to a closed-nine-bucket top level via `placement_rules.place` (an invented bucket raises), and below-threshold routes to a coarse needs_review bucket — never a silent fine label.

## Deferred Work (for the phase verifier)
- **FR-C6 is NOT validated live** — only its code path exists (mock-verified). The vision-model install + live coarse-routing run + the OR-5 keep/de-scope decision are deferred to a manual, offline, localhost-only, human-verified user step (logged in `deferred-items.md`, gated by the resolved blocking-human checkpoint). `[vision].enabled` defaults OFF so the deferred slice is inert until the user opts in.
- **FR-S10 IS complete** — code + tests pass with no endpoint; the `@slow` real-binary thumbnail test runs when exiftool/sips/ffmpeg are present and skips cleanly otherwise.
- No live vision integration test exists (there is no endpoint in this environment); all coarse-routing tests run against the deterministic mock.

## User Setup Required
**A second, vision-capable local model requires manual, human-verified install before any real vision run** — and only if the OR-5 cost/benefit justifies keeping the slice. See the 5 deferred steps in `deferred-items.md` (§03-08). No cloud service is ever configured (DD-12).

## Next Phase Readiness
- **Requirements marked complete this plan:** FR-S10 (thumbnail sidecars — code + tests pass without an endpoint).
- **NOT marked complete:** FR-C6 (vision-routing code path only — live coarse-routing validation + the OR-5 keep/de-scope decision deferred).
- The slice is fully separable: with `[vision].enabled=false` (the default) the rest of Phase 3 is unaffected; if the pilot's OR-5 numbers are poor the whole slice can be dropped with zero blast radius (D3-08).

## Self-Check: PASSED

All 5 created files present on disk; 3 modified. All 4 task commits (`09ba5dd`, `db1d4f3`, `233945d`, `f238948`) verified in git history. Full non-slow suite green (475 passed, 3 skipped — +18 over the 03-06 baseline); the `@slow` suite is 6 passed / 2 skipped (the endpoint-dependent parity + pilot ITs skip cleanly, nothing fails). Ruff clean on all new/modified files (the only remaining ruff error is the pre-existing, already-deferred `tests/unit/test_bundles.py` B007).

---
*Phase: 03-classification-m2*
*Completed: 2026-07-08*
