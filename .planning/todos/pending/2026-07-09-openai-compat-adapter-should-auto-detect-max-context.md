---
created: 2026-07-09T01:55:00.000Z
title: "openai_compat adapter: auto-detect max_context (or fail with a clear message)"
area: general
files:
  - src/diskarchiver/llm/adapters/openai_compat.py:110
  - src/diskarchiver/llm/adapters/openai_compat.py:147
  - src/diskarchiver/llm/batch.py:85
---

## Problem

The openai_compat adapter reads `max_context` from config only
(`self._max_context = int(cfg.get("max_context", 0) or 0)`, line 110) and never
detects it from the endpoint. If the `[llm]` table omits `max_context`, it defaults
to 0, and the Tier-2 batch packer aborts the whole run with:

```
ValueError: cannot pack Tier-2 batches against an un-probed context window
(max_context <= 0); probe the provider first
```

A user standing up MLX exactly per the documented setup (memory `mlx-endpoint-setup`)
has no `max_context` in their toml and hits this cryptic failure the first time they
run `classify --tier2`. Discovered during the dry-run (quick `260709-c73` / `260709-ek1`);
worked around by manually adding `max_context = 32768` to `diskarchiver.toml`.

## Solution

Make the context window robust without manual config:

1. **Auto-detect in `probe()`:** query the OpenAI-compatible endpoint for the model
   context length where available (e.g. `/v1/models` metadata, or the served
   model's config) and populate `Capabilities.max_context`. mlx_lm.server may not
   expose it — so also:
2. **Clear, actionable error:** if it still can't be determined, the packer's
   `ValueError` (batch.py:85) should name the exact fix — "set `[llm] max_context`
   in diskarchiver.toml to the model's context window (e.g. 32768 for
   Qwen2.5-14B)" — instead of "probe the provider first".
3. Optionally document `max_context` in the MLX setup notes as a required `[llm]` key.

Low-risk, improves first-run UX for the local-only Tier-2 path (A3/DD-12). Not a
correctness bug — the packer's refusal is a fail-safe — but a sharp usability edge.
