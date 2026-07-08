---
type: quick
slug: fix-lint-nit
created: 2026-07-08
---

# Quick Task: Fix the lint nit

Rename the unused loop variable `ext` → `_ext` in
`tests/unit/test_bundles.py:86` to clear the sole `ruff` B007 finding
(unused-loop-control-variable). Pre-existing since Phase 2 (`02-05`);
surfaced during the Phase 3 code-only re-verification.

## Tasks

- [x] Rename `ext` → `_ext` in `test_flat_never_bundle_excluded_even_if_dir`
- [x] Verify `ruff check .` passes and bundle tests stay green
