---
phase: quick-260709-k2o
plan: 01
subsystem: classification / selection (Tier-1 + Tier-2 LLM)
tags: [rename, refactor, terminology, FR-C9, DD-2, FR-C4, FR-C5]
requires: []
provides:
  - "diskarchiver.selection package (was diskarchiver.disposition)"
  - "classify --select flag (was --disposition)"
  - "selection_skip_min_confidence config key (old key read as fallback)"
affects:
  - "every module importing the old disposition package"
  - "CLI: classify verb; export --stage filter"
  - "SPEC.md prose (FR-C9/DD-2/FR-C4/§8/§10/§11/§15 glossary)"
tech-stack:
  added: []
  patterns: ["quote-safe mechanical rename preserving sanctioned on-disk/on-wire tokens"]
key-files:
  created: []
  modified:
    - src/diskarchiver/selection/  # git mv from disposition/ (history preserved)
    - src/diskarchiver/cli.py
    - src/diskarchiver/commands/classify.py
    - src/diskarchiver/commands/export.py
    - src/diskarchiver/classify/tier2.py
    - src/diskarchiver/classify/tree_verdict.py
    - src/diskarchiver/llm/schema.py
    - src/diskarchiver/llm/prompt.py
    - src/diskarchiver/catalog/schema_m1.sql
    - tests/unit/test_selection.py  # git mv from test_disposition.py + proof tests
    - SPEC.md
decisions:
  - "D-k2o-1: export --stage accepts both 'selection' and legacy 'disposition', mapping both to the stored token 'disposition'."
  - "D-k2o-2: FR-C4 on-wire JSON key stays 'disposition'; renamed to 'selection' in docs only."
  - "D-k2o-3: config key selection_skip_min_confidence with old-key fallback for hand-written live configs."
  - "DEVIATION: a THIRD sanctioned literal (Tier-1 prompt vocabulary 'Allowed dispositions: keep, skip.') was preserved — the plan's Gate D/E omitted it; it feeds disp_pv (prompt_version)."
metrics:
  duration: ~45 min
  completed: 2026-07-09
---

# Phase quick-260709-k2o: Rename "disposition" → "selection" Summary

Mechanical-but-wide rename of the stage-1 concept "disposition" to "selection" across the
module directory, code symbols, CLI flag, config key, docstrings, SQL comments, SPEC prose,
and tests — while preserving the on-disk `classifications.stage` token and the FR-C4 on-wire
JSON field name as the literal byte string `disposition` so FR-C5 idempotency against the live
80k-row ADATA catalog is untouched (no prompt_version/input_digest bump, no re-run).

## What Changed

- **Task 1 (`dab1443`):** `git mv src/diskarchiver/disposition → src/diskarchiver/selection`
  (history preserved) and rewrote every `diskarchiver.disposition` / `..disposition` import
  path across src/ and tests/. Symbols left intact; 513 non-slow tests green.
- **Task 2 (`1b5f5aa`):** renamed every disposition identifier → selection: functions
  (`compose_object_selections`, `_run_selection`), constants (`SELECTION_SCHEMA`,
  `SELECTION_MAX_BATCH`, `_SELECTION_*_SQL`, `DEFAULT_SELECTION_SKIP_MIN_CONFIDENCE`), the
  `disposition_rules` alias, CLI flag `--disposition → --select` (param `select`), config key
  `selection_skip_min_confidence` (D-k2o-3 fallback), export `--stage` value mapping (D-k2o-1),
  audit-event kinds (`selection-compose/-approve/-defer/-reject`, `classify-selection`),
  docstrings/comments/SQL comments, and test identifiers. `git mv test_disposition.py →
  test_selection.py`. ruff auto-organized imports; 513 non-slow tests green.
- **Task 3 (`9b62206`):** renamed SPEC.md prose (FR-C9 "Selection stage", DD-2, C4 row, M1/M2
  milestone rows, FR-I1/I2, §8 stage descriptions, FR-C4 doc schema `{selection: keep|skip}`)
  with the two mandated quoted-token exception notes; added positive proof tests that a written
  rule verdict's stored `stage` is still `"disposition"` and the FR-C4 schema field is still
  named `"disposition"`; confirmed `test_prompt_version_supersede.py` unchanged. 515 green.

## The Sanctioned Byte Strings (provably unchanged)

1. **Stored `stage` token** — every quoted `'disposition'`/`"disposition"` stage VALUE in SQL
   and Python (CHECK constraint, WHERE clauses, `_STAGE_TAG`/`_SCHEMA_BY_STAGE` keys, batch/
   digest args). Proof: `test_stored_stage_token_is_still_disposition`.
2. **FR-C4 wire field name** — `Field("disposition", ...)` in `SELECTION_SCHEMA`,
   `verdict["disposition"]` reads, and the mock adapter `"disposition": "keep"` output. Proof:
   `test_fr_c4_wire_field_name_is_still_disposition` + `test_prompt_version_supersede.py`.

## Deviations from Plan

### Auto-fixed / adjustments (documented)

**1. [Rule 1 — plan gate defect] A THIRD sanctioned literal was preserved: the Tier-1 prompt
vocabulary string.**
- **Found during:** Task 2.
- **Issue:** `llm/prompt.py` `_vocabulary_block("disposition")` returns
  `"Allowed dispositions: keep, skip. …"`. That string is rendered into the disposition-stage
  `system` block, which is BLAKE3-hashed into `disp_pv` (the disposition-stage `prompt_version`,
  persisted as `source` on Tier-2 tree verdicts via `run_tier2`). The plan's sanctioned-literal
  list and Gate D/E omitted it — renaming the word would bump `disp-v1`, supersede live
  tree-selection rows, and trigger the exact ADATA re-run the plan forbids (T-k2o-03).
- **Fix:** left the string byte-identical and added a `SANCTIONED LITERAL` guard comment above
  it (and a mirror note on `SELECTION_SCHEMA`). This upholds the plan's PRIMARY intent
  (prompt_version stability) over its literal Gate D/E, which was over-broad. `PLACEMENT_SCHEMA`
  has no disposition field, so `place_pv` and the 300 live placement rows are unaffected.
- **Files:** `src/diskarchiver/llm/prompt.py:97`.

**2. [D-k2o-3 back-compat] Config fallback key left in source (Gate D exception).**
- The read site keeps `classify_cfg.get("selection_skip_min_confidence",
  classify_cfg.get("disposition_skip_min_confidence", DEFAULT))` so a hand-written live config
  using the pre-rename key keeps working, as the plan directed. The quoted legacy key
  `"disposition_skip_min_confidence"` therefore survives Gate D by design.
- **Files:** `src/diskarchiver/classify/tier2.py:208`.

**3. [Rule 1 — test fix] Reverted one wrongly-renamed wire-field kwarg.**
- The quote-safe prose regex renamed a `disposition="keep"` `dict.update(...)` kwarg (the wire
  field) to `selection=` in `tests/unit/test_schema_and_retry.py:99`, breaking schema
  validation. Reverted to `disposition="keep"`. (The `_seed_object(selection=...)` calls in
  test_ingest.py are a consistently-renamed helper PARAM writing the category value — the row
  still stores the `'disposition'` stage token; left as-is.)

**4. [Rule 3 — blocking] ruff import-order.**
- The module-path rename reordered alphabetically-sorted imports; `ruff check --fix` reorganized
  them (10 I001 fixes). No behavior change.

No architectural (Rule 4) changes; no new dependencies (zero-dep core intact).

## Verification (completion gate — all pass)

- `test ! -d src/diskarchiver/disposition && test -d src/diskarchiver/selection` — OK
- `grep -rn 'diskarchiver\.disposition' src/ tests/` — 0
- Gate D / Gate E survivors in src/ — exactly the 2 documented sanctioned literals
  (prompt.py:97, tier2.py:208), nothing else
- `grep -rn '\-\-disposition' src/ tests/` — 0
- Stored-token + wire-field proof tests present and passing
- `uv run ruff check .` — All checks passed!
- `uv run pytest -m "not slow" -q` — 515 passed, 4 skipped, 8 deselected
- SPEC.md uses "selection" with the two quoted-token exception notes intact

## Self-Check: PASSED

- Commits `dab1443`, `1b5f5aa`, `9b62206` — all present in git log.
- `src/diskarchiver/selection/rules.py` (with `compose_object_selections`) and
  `tests/unit/test_selection.py` — both present.
