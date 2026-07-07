# Deferred items — Phase 03 (classification / M2)

Out-of-scope discoveries logged during plan execution (not fixed; not caused by
the current task's changes).

| Found during | File | Issue | Disposition |
|--------------|------|-------|-------------|
| 03-03 (full-suite ruff run) | `tests/unit/test_bundles.py:85` | Ruff B007: unused loop variable `ext` in `test_flat_never_bundle_excluded_even_if_dir` (rename to `_ext`). Pre-existing (present at HEAD~3, before 03-03). | Deferred — unrelated Phase-2 test file, out of scope for 03-03. Trivial one-line fix for a future quick pass. |
