---
type: quick
slug: fix-lint-nit
status: complete
created: 2026-07-08
completed: 2026-07-08
---

# Summary: Fix the lint nit

Renamed the unused loop-control variable `ext` → `_ext` in
`tests/unit/test_bundles.py:86` (`test_flat_never_bundle_excluded_even_if_dir`),
clearing the sole outstanding `ruff` B007 finding.

## Result

- `ruff check .` → **All checks passed!** (exit 0)
- `pytest tests/unit/test_bundles.py` → **10 passed**
- One line changed, test-only; no source/behavior change.

## Context

Pre-existing since Phase 2 commit `ebb3f91` (`test(02-05)`); surfaced during the
Phase 3 code-only re-verification. Not a Phase 3 regression.
