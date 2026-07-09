---
quick_id: 260709-ek1
title: "Fix O(files²)-per-directory hotspot in disposition compose"
status: complete
date: 2026-07-09
commit: 39bf1a2
---

# Summary — 260709-ek1

**Outcome: complete.** The O(files²)-per-directory hotspot in
`compose_object_dispositions` is fixed, verdicts are provably unchanged, and the
real corpus now composes in **29 s** (was killed at 44 min). This unblocked the
Tier-2 dry-run.

## Done (commit `39bf1a2`)

- **Per-directory memoization** — `compose_object_dispositions` now computes the
  backup resolution + `classify_directory` verdict + sibling set **once per
  `(drive, parent)`** and reuses them for every member sighting. Only the genuinely
  per-name junk_always + AppleDouble filter stays in the loop. O(files²)→O(files).
- **`sighting_verdict` split** — extracted `sighting_verdict_with_dir(...)` that
  takes a pre-computed `DirVerdict`; the public `sighting_verdict` now delegates to
  it, so its behavior is identical (same computation, same order).
- **`appledouble_verdict`** — O(1) set membership when handed a set (was rebuilding
  a set each call).
- **Perf-regression guard** — new test: a 3,000-file directory composes in < 2 s
  (post-fix it's milliseconds; a regression to O(n²) would blow past it).

## Verification

- `uv run pytest -k disposition` → 18 pass (verdicts identical — the semantics proof).
- Full suite: **519 passed, 5 skipped, 1 failed**. The one failure
  (`test_two_adapter_parity` — HTTP 404) is the deferred Ollama-parity IT needing a
  live endpoint; unrelated to this change (touches no HTTP code).
- **Real corpus:** `classify adata --disposition` → 65,380 objects classified in
  **29 s**. Distribution: **64,903 keep + 477 skip:junk** (AppleDouble/`.DS_Store`
  on a Mac-origin drive; no backup-tree markers → the rest default-keep, D2-03).

## Impact

- Resolves todo `6759c4c` (moved to completed).
- Unblocks the Tier-2 dry-run (`260709-c73`): the disposition/objects layer now
  exists (64,903 keep objects = the placement remainder). The bounded Tier-2 run
  is proceeding against the live MLX endpoint.

## Follow-up filed

- `max_context` config gap — the openai_compat adapter does NOT auto-detect the
  model context window; without `[llm] max_context` the Tier-2 packer fails with a
  cryptic "un-probed context window" error. Hit during the dry-run; fixed locally by
  setting `max_context = 32768` (Qwen2.5-14B) in the gitignored `diskarchiver.toml`.
  Captured as a todo for a proper auto-detect / clearer error.
