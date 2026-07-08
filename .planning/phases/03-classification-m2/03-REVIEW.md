---
phase: 03-classification-m2
reviewed: 2026-07-08T00:00:00Z
depth: standard
files_reviewed: 32
files_reviewed_list:
  - config/categories.toml
  - src/diskarchiver/classify/__init__.py
  - src/diskarchiver/classify/coverage.py
  - src/diskarchiver/classify/excerpt.py
  - src/diskarchiver/classify/pilot.py
  - src/diskarchiver/classify/placement_rules.py
  - src/diskarchiver/classify/provenance.py
  - src/diskarchiver/classify/tier2.py
  - src/diskarchiver/classify/tree_verdict.py
  - src/diskarchiver/cli.py
  - src/diskarchiver/commands/classify.py
  - src/diskarchiver/commands/estimate.py
  - src/diskarchiver/commands/export.py
  - src/diskarchiver/commands/pilot.py
  - src/diskarchiver/config.py
  - src/diskarchiver/feedback/__init__.py
  - src/diskarchiver/feedback/miner.py
  - src/diskarchiver/llm/__init__.py
  - src/diskarchiver/llm/adapters/__init__.py
  - src/diskarchiver/llm/adapters/mock.py
  - src/diskarchiver/llm/adapters/ollama_native.py
  - src/diskarchiver/llm/adapters/openai_compat.py
  - src/diskarchiver/llm/batch.py
  - src/diskarchiver/llm/estimate.py
  - src/diskarchiver/llm/prompt.py
  - src/diskarchiver/llm/protocol.py
  - src/diskarchiver/llm/retry.py
  - src/diskarchiver/llm/schema.py
  - src/diskarchiver/llm/validate.py
  - src/diskarchiver/vision/__init__.py
  - src/diskarchiver/vision/classify.py
  - src/diskarchiver/vision/thumbnails.py
findings:
  critical: 0
  warning: 7
  info: 5
  total: 12
status: issues_found
---

# Phase 3: Code Review Report

**Reviewed:** 2026-07-08T00:00:00Z
**Depth:** standard
**Files Reviewed:** 32
**Status:** issues_found

## Summary

Phase 3 (Tier-1 deterministic placement, local-only Tier-2 LLM, vision slice,
export/estimate/pilot/feedback) was reviewed at standard depth against the four
named invariants (NFR-1/G5 no source writes; DD-12/T-3-02 localhost-only; FR-C5
auditability/idempotency; prompt-injection/schema gating).

The two most safety-critical paths hold up well under scrutiny:

- **The G1 disposition keep-default is correct.** `tree_verdict._tree_verdict_row`
  only records a skip when the model returned `skip` with a concrete reason, was
  not self-flagged `needs_review`, and cleared the strict 0.90 threshold;
  everything else (including a reason-less or below-threshold skip) falls back to
  `keep`. `propagate` then applies keep-dominance over *all* live sightings
  (not just tree-member sightings) plus the sensitive/Time-Machine absolute
  overrides, so an object sighted anywhere outside a skip tree cannot be
  false-skipped. No blocker found in the false-skip path.
- **Schema gating is sound.** `validate` rejects non-objects, extra keys, missing
  fields, wrong types, out-of-enum values, out-of-range numbers, and `bool`
  masquerading as a number, and the closed nine-bucket `place()` guard rejects any
  top-level bucket outside the frozen set (T-3-06). SQL is uniformly parameterized
  or module-constant; the `IN (...)` placeholder strings are built from `?`
  counts, not values — no injection surface found.
- **No autonomous source write found.** Every file read in Tier-2/vision is the
  CAS or a destination sidecar; the only builtin write-open is `export --out`
  (an explicit user-supplied path).

The findings below are correctness, auditability, and localhost-guard defects that
do not sink the phase but should be fixed. The two that matter most: the factory
localhost guard accepts a **non-loopback** address (`0.0.0.0`), contradicting its
own "loopback-only" contract; and the mined FR-C7 exemplars are **never threaded
into the model input**, which both makes the feedback loop inert and makes the
recorded `input_digest`/`prompt_version` diverge from the actual model input the
moment exemplars are ever supplied.

## Warnings

### WR-01: Factory localhost guard accepts non-loopback `0.0.0.0`

**File:** `src/diskarchiver/llm/__init__.py:36`
**Issue:** `_LOCAL_HOSTS` in the provider factory includes `"0.0.0.0"` and the
comment calls the set "Loopback hostnames". `0.0.0.0` is **not** a loopback
address — it is the unspecified/wildcard address. The module docstring claims the
abstraction "admits no remote endpoints, ever" and the guard is described as
protecting the 03-06 adapters "BEFORE any adapter import". This directly
contradicts the stated DD-12/T-3-02 invariant ("reject non-loopback hosts"). The
two real adapters (`ollama_native.py:35`, `openai_compat.py:38`) use the
stricter set `{"localhost", "127.0.0.1", "::1"}` and would reject `0.0.0.0` at
construction, so this is defended in depth today (and `0.0.0.0` is not a route to
a cloud host), which is why it is a warning rather than a blocker — but the
authoritative guard is wrong, and any future adapter trusting only the factory
would let a non-loopback host through.
**Fix:**
```python
# Match the adapters' stricter set; drop the wildcard address.
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
```

### WR-02: Path-signal document tokens match as unbounded substrings (misplacement)

**File:** `src/diskarchiver/classify/placement_rules.py:131`
**Issue:** `if token in lowered` tests each `_PATH_DOC_TOKENS` entry as a raw
substring of the whole lowercased parent path. Short tokens over-match across word
boundaries: `"tax"` matches `taxonomy`, `taxi`, `syntax`, `contax`; `"legal"`
matches `paralegal`, `legalese`; `"invoice"` matches `invoiced`. Any document-family
object sighted under such an incidentally-named directory is rerouted to
`documents/` on a false signal. Placement misplacements are recoverable (D3-10 /
FR-P6), so this is a warning, but it silently degrades Tier-1 accuracy against the
FR-C2 bar.
**Fix:** match against path *components*, not the joined string, with exact
(or word-boundary) comparison:
```python
components = {c for parent in parent_dirs for c in parent.lower().split("/")}
for index, token in enumerate(_PATH_DOC_TOKENS):
    if token in components:            # exact component, not substring
        matched.append((index, token))
```

### WR-03: FR-C7 exemplars are never threaded into the model input (FR-C5 digest divergence)

**File:** `src/diskarchiver/classify/tier2.py:132`, `src/diskarchiver/classify/tree_verdict.py:139`, `src/diskarchiver/vision/classify.py:194`
**Issue:** Both adapters render the prompt with `item.get("exemplars", [])`
(`ollama_native.py:112`, `openai_compat.py:118`), but no code path ever sets
`item["exemplars"]`. Meanwhile `_input_digest(...)` and `prompt_version(...)` are
computed by the orchestrators from `render_prompt(..., list(exemplars))`. Two
consequences:
  1. **FR-C7 is inert** — mined exemplars (`feedback/miner.py`) are surfaced only
     in `pilot --feedback` output and never reach the model, so the few-shot
     feedback loop has no effect on classification.
  2. **FR-C5 auditability breaks the moment exemplars are non-empty** — the
     recorded `input_digest`/`source` (via `prompt_version`) would embed the
     exemplar block, but the adapter renders the prompt *without* exemplars
     (item has no `exemplars` key), so the recorded provenance would no longer be
     "BLAKE3 of exactly the rendered model input". Latent today because every
     call site passes `exemplars=()`, but the mismatch is baked into the seam.
**Fix:** thread the exemplars onto each item before the provider call so the
adapter renders exactly what was hashed:
```python
for item in items:
    item["exemplars"] = list(exemplars)
    item["excerpt"] = excerpt_mod.read_excerpt(cfg, item["hash"])
    item["input_digest"] = _input_digest("placement", item, exemplars)
```
(and the equivalent in `tree_verdict.classify_ambiguous_trees` and
`vision.classify_images`).

### WR-04: Vision routing sends no image to the model (FR-C6 non-functional)

**File:** `src/diskarchiver/vision/classify.py:191-199`
**Issue:** `classify_images` reads the thumbnail bytes, stores them on
`item["thumbnail"]`, and folds them into `input_digest`, but neither adapter ever
reads `thumbnail` and neither builds a multimodal request — `_build_payload`
constructs text-only `system`/`data` messages (`openai_compat.py:120-135`,
`ollama_native.py:114-124`). So a "vision" run drives a vision-capable model that
never actually receives the image; the recorded coarse verdicts are produced blind
from directory/size metadata only. This defeats FR-C6. Impact is bounded (the
slice is off by default per `[vision].enabled`, every output is a `needs_review`
coarse row a human reviews, and the live vision run is a deferred manual step), so
it is a warning, but the feature cannot work as written.
**Fix:** add image transport to the adapter request (OpenAI `image_url` content
part / Ollama `images`) fed from `item["thumbnail"]`, or explicitly gate/skip the
vision routing until multimodal transport exists so it cannot silently record
metadata-only "vision" verdicts under a vision `source` tag.

### WR-05: Non-deterministic confidence/input_digest on propagated multi-tree objects (idempotency)

**File:** `src/diskarchiver/classify/tree_verdict.py:225-236`
**Issue:** The `sightings` query has no `ORDER BY`, and
`governing.setdefault(h, skip_trees[tree_instance_id])` captures the
*first-encountered* skip tree's `confidence` and `input_digest` for an object that
is a member of more than one skip tree. The recorded `category` is deterministic
(computed via `reason_precedence` over the full reason set), but the
`confidence`/`input_digest` written to the propagated row depend on row-iteration
order, which SQLite does not guarantee to be stable across runs/vacuums. FR-C5
requires a re-run to reproduce identical rows; for objects spanning multiple skip
trees this can drift.
**Fix:** order the scan and pick the governing tree deterministically:
```python
sightings = conn.execute(
    f"SELECT id, hash, tree_instance_id FROM files "
    f"WHERE hash IN ({mh_ph}) AND missing_since_scan_id IS NULL "
    f"ORDER BY hash, tree_instance_id",
    member_hashes,
).fetchall()
# and choose the lowest tree id deterministically rather than setdefault-first:
if h not in governing or tree_instance_id < governing_tid[h]:
    governing[h] = skip_trees[tree_instance_id]; governing_tid[h] = tree_instance_id
```

### WR-06: Malformed labelled-slice id crashes `pilot` with a traceback

**File:** `src/diskarchiver/classify/pilot.py:93-96`, `src/diskarchiver/commands/pilot.py:29-52`
**Issue:** `_decode_id` calls `bytes.fromhex(hex_part)` on ids taken verbatim from
the user-supplied labelled JSON. `_load_labelled` validates only that `id`/`stage`
are present, not that `id` is valid hex of even length. A non-hex or odd-length id
raises `ValueError` inside `_collect_results`, which is uncaught in
`run_pilot`/`commands.pilot.run` — a raw traceback, violating this codebase's
consistent "clean ClickException, never a traceback" convention (e.g. `report`,
`estimate`, `export`).
**Fix:** validate/decode defensively at load time:
```python
try:
    _decode_id(str(rec["id"]))
except ValueError as exc:
    raise click.ClickException(
        f"labelled record id {rec['id']!r} is not a valid hex hash: {exc}"
    ) from exc
```

### WR-07: `vision/classify` couples to private symbols across modules

**File:** `src/diskarchiver/vision/classify.py:40,184`
**Issue:** The vision module imports the private constant
`from diskarchiver.classify.tier2 import _PLACEMENT_LLM_UPSERT_SQL` and calls the
private helper `thumbnails._staging_root(cfg)`. Both are underscore-private API of
other modules; a refactor of `tier2` or `thumbnails` (e.g. renaming the upsert or
changing the staging-root signature) silently breaks vision with no import-time
signal, and the shared upsert SQL now has two owners. This is fragile coupling
around the catalog-write contract.
**Fix:** promote the shared placement upsert SQL (and the `staging/` root helper)
to a public shared location (e.g. a `classify/_sql.py` constant and a public
`thumbnails.staging_root(cfg)`), and import those, so the write contract has one
public owner.

## Info

### IN-01: `_hexit` duplicated in three modules

**File:** `src/diskarchiver/classify/coverage.py:41`, `src/diskarchiver/classify/provenance.py:30`, `src/diskarchiver/commands/export.py:46`
**Issue:** The identical BLOB-to-hex helper is copy-pasted three times (each
comment even cites "the reports.py idiom").
**Fix:** hoist one `_hexit` into a shared util module and import it.

### IN-02: `_staging_root` duplicated

**File:** `src/diskarchiver/classify/excerpt.py:27`, `src/diskarchiver/vision/thumbnails.py:61`
**Issue:** Two byte-identical implementations of `<destination>/staging`; the
`excerpt` copy is even documented as "mirrors commands/capture.py", so the same
logic now lives in at least three places and can drift.
**Fix:** define the staging-root resolver once and reuse it.

### IN-03: `_OBJECT_SIZE_SQL` duplicated

**File:** `src/diskarchiver/llm/batch.py:158`, `src/diskarchiver/vision/classify.py:83`
**Issue:** The same `SELECT size FROM objects WHERE hash=?` constant is redefined
in both modules.
**Fix:** share the single constant.

### IN-04: `validate` number-range check assumes non-`None` bounds

**File:** `src/diskarchiver/llm/validate.py:51`
**Issue:** `if not (field.minimum <= value <= field.maximum)` raises `TypeError`
(not `SchemaError`) if a future `number` field is declared without both bounds.
Safe today because the only number field (`confidence`) sets `minimum=0,
maximum=1`, but the checker would crash rather than reject for an unbounded number
field, and `to_json_schema` would emit `"minimum": null`.
**Fix:** guard `None` bounds (treat as `-inf`/`+inf`) before the range comparison.

### IN-05: Model `dest_path_suggestion` stored unsanitized

**File:** `src/diskarchiver/classify/tier2.py:90-96`
**Issue:** `dest_suggestion` is recorded verbatim from the model's free-text
`dest_path_suggestion` (e.g. it could contain `../` or absolute-path text). The
module docstring is explicit that this is a suggestion *string* only and that
sanitization/collision handling is M3 (§12.2), so this is not currently a path
traversal — noted so the M3 materialization step does not treat this stored value
as a trusted path.
**Fix:** ensure the M3 path-resolution step sanitizes/normalizes and re-anchors
`dest_suggestion` under the destination before it is ever used as a filesystem
path.

---

_Reviewed: 2026-07-08T00:00:00Z_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_
