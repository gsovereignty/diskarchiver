---
status: partial
phase: 03-classification-m2
source: [03-VERIFICATION.md, deferred-items.md]
started: 2026-07-08T00:00:00Z
updated: 2026-07-08T00:00:00Z
---

# Phase 03 — Human Verification (M2 gate)

All code for Phase 3 is complete and verified (495 tests pass; verifier scored 5/5
must-haves code-complete). The items below **cannot be closed in code** — they require a
human with a real, **localhost-only** LLM runtime. Full step-by-step instructions live in
`deferred-items.md`; this file is the checklist the re-verification will close against.

## Current Test

[awaiting human — run the live 1k-object M2-gate pilot]

## Tests

### 1. NFR-7 — validated compute ceiling (the M2 gate artifact)
expected: Live 1k-object pilot against a real localhost endpoint produces acceptable
review bars (ZERO unreviewed disposition false-skips, ≈90% correct placement bucket) and
a measured `tokens_per_sec` that validates the full-corpus ≤~2-week (336 h) projection.
how: complete the 5 runtime-install steps in `deferred-items.md` (§03-06), then
`uv run diskarchiver pilot --labelled <slice.json> --json`; write calibrated D3-11
thresholds into `[classify]` in `diskarchiver.toml`.

### 2. NFR-11 — two-adapter parity (live proof)
expected: The SAME batch through the OpenAI-compatible (MLX) and native Ollama adapters
produces identical catalog effects; both reachable ONLY on localhost.
how: with both endpoints up, `uv run pytest tests/integration/test_two_adapter_parity.py -m slow`
(currently SKIPS).

### 3. FR-C7 — feedback improves later batches (live)
expected: Corrections gathered during the pilot review, mined via
`uv run diskarchiver pilot --feedback` (exemplars) and `classify --tier2 --feedback`,
measurably improve a subsequent batch. (Wiring is code-complete + mock-proven; this
confirms it against real inference.)

### 4. FR-C6 — vision-assisted classification (OPTIONAL/stretch)
expected: With `[vision].enabled = true` and a verified vision model, `classify <slug> --vision`
coarsely routes the EXIF-less subset acceptably (OR-5 cost/benefit → KEEP or DE-SCOPE).
NOTE: a known open defect (review WR-04) means the vision adapter does **not yet transmit
the thumbnail image** to the model — this must be fixed before FR-C6 can pass live. It was
intentionally left out of the post-verification gap-closure scope.

### 5. FR-Q5 parquet export (OPTIONAL, lowest priority)
expected: After verifying + installing `pyarrow` under an optional extra,
`export --format parquet` round-trips. (JSON/CSV core is complete and green today.)

## How to close this phase

After completing items 1–3 (and optionally 4–5), re-run `/gsd-execute-phase 3` (it will
re-verify) or `/gsd-verify-work 3`. When verification returns `passed`, mark Phase 3
complete in ROADMAP.md.
