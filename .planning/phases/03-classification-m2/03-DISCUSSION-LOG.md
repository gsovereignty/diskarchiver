# Phase 3: Classification (M2) - Discussion Log

> **Audit trail only.** Do not use as input to planning, research, or execution agents.
> Decisions are captured in CONTEXT.md — this log preserves the alternatives considered.

**Date:** 2026-07-07
**Phase:** 3-Classification (M2)
**Areas discussed:** Local model & runtime, Optional scope in M2, Pilot bar & threshold, Taxonomy finalization

---

## Area selection

| Option | Description | Selected |
|--------|-------------|----------|
| Local model & runtime | OR-6 M2 gate — which model/runtime/hardware | ✓ |
| Optional scope in M2 | Which optional/stretch items land in the phase | ✓ |
| Pilot bar & threshold | Define "pilot review acceptable" + confidence threshold | ✓ |
| Taxonomy finalization | Sanity-check/adjust taxonomy vs real M1 data (Q-15) | ✓ |

**User's choice:** All four areas.

---

## Local model & runtime

### Q1 — Runtime
| Option | Description | Selected |
|--------|-------------|----------|
| Ollama (native) | Native API, first-class structured outputs + GBNF | |
| LM Studio | OpenAI-compat, strictness varies | |
| llama.cpp server | OpenAI-compat + GBNF | |
| vLLM | XGrammar guided decoding, heaviest | |

**User's choice (free text):** "MLX models on osx but also a fallback for other OS"
**Notes:** MLX is Apple-Silicon-native (fastest local path on the user's hardware), served over an
OpenAI-compatible endpoint → reached via the NFR-11 OpenAI-compat adapter (no new code path). A
cross-OS fallback runtime is wanted for portability. → D3-01/02/03.

### Q2 — Hardware
| Option | Description | Selected |
|--------|-------------|----------|
| Apple Silicon (32–64GB) | Runs 8B–14B comfortably; 32B slower | ✓ |
| Apple Silicon (≥128GB) | Runs 32B–70B | |
| Discrete GPU box | Favors vLLM/XGrammar | |
| Modest laptop (≤16GB) | ~7B–8B quantized only | |

**User's choice:** Apple Silicon (32–64GB) → bounds model to the 8B–14B class.

### Q3 — Model pick
| Option | Description | Selected |
|--------|-------------|----------|
| Benchmark a shortlist | Pilot compares 2–3 MLX models, pick winner | |
| Pin Qwen2.5-14B class | Target one known-strong structured-output model, document the dependency | ✓ |
| I have a specific model | User names one | |

**User's choice:** Pin Qwen2.5-14B class → D3-01.

### Q4 — Cross-OS fallback
| Option | Description | Selected |
|--------|-------------|----------|
| Ollama (native) | NFR-11 native adapter; gives the ≥2-adapter IT its 2nd code path | ✓ |
| llama.cpp server | Same OpenAI-compat adapter as MLX | |
| Defer — macOS-only for M2 | Prove on MLX only, fallback in M6 | |

**User's choice:** Ollama (native) → D3-03.

---

## Optional scope in M2

| Option | Description | Selected |
|--------|-------------|----------|
| FR-C8 estimator + caps | Run estimator + hard caps; NFR-7 enforcement (effectively required) | ✓ |
| FR-C7 feedback loop | Corrections → few-shot exemplars / new rules | ✓ |
| FR-S10 + FR-C6 vision | Thumbnails + vision-assisted image classification (heaviest add) | ✓ |
| FR-Q5 export | Catalog subset export to JSON/CSV/parquet | ✓ |

**User's choice:** All four → D3-06..D3-09.
**Notes:** Vision (FR-S10+C6) flagged as the heaviest add (2nd vision model + thumbnail path + pulls
OR-5 in); planner to keep it a separable, de-scopable slice. First AskUserQuestion attempt returned no
answer; re-asked with identical options and the user selected all four.

---

## Pilot bar & threshold

### Q1 — Acceptance bar
| Option | Description | Selected |
|--------|-------------|----------|
| Asymmetric | Disposition: zero unreviewed false-skips; placement: ~90% bucket | ✓ |
| Strict on both | ≥95% on both disposition and placement | |
| Disposition-only gate | Only disposition gates M2; placement proven at M3 | |

**User's choice:** Asymmetric → D3-10.
**Notes:** Matches the real cost structure — disposition false-skip = data loss at retirement;
placement error = cheap FR-P6 migration.

### Q2 — Confidence threshold
| Option | Description | Selected |
|--------|-------------|----------|
| Calibrate from pilot | Threshold set from the reliability curve to hit the bar | ✓ |
| Conservative (more review) | Bias high, more items to review | |
| Throughput (less review) | Bias low, more auto-accepts | |

**User's choice:** Calibrate from pilot → D3-11.

---

## Taxonomy finalization

### Q1 — Finalization approach
| Option | Description | Selected |
|--------|-------------|----------|
| Active sanity-check | Report real data vs taxonomy, adjust 2nd-level folders before freezing | ✓ |
| Lock v1 as-is | Trust current taxonomy, evolve via FR-P6 later | |
| Report only, no changes | Report as artifact, no structural edits this phase | |

**User's choice:** Active sanity-check → D3-12. Top-level nine buckets stay frozen; only 2nd level in play.

### Q2 — Misfit handling
| Option | Description | Selected |
|--------|-------------|----------|
| Route to review | Top-level bucket + `needs_review` for 2nd-level; never invent a folder | ✓ |
| Propose new 2nd-level | LLM suggests a folder name for batch approval | |
| Best-fit, no flag | Force into closest existing, silent | |

**User's choice:** Route to review → D3-13. User rejected auto-proposing folders and silent best-fit.

---

## Claude's Discretion

- Prompt design specifics (Q-16): scratchpad-first JSON ordering, verbatim §12.1 taxonomy injection,
  closed-enum vocabulary, fenced untrusted-input block, `prompt_version` content-hash scheme.
- Placement excerpt size (Q-8), Tier-2 batch sizing (Q-18), tree/directory verdict propagation (Q-20).
- Feedback-loop mechanics (Q-19) — exemplar vs rule, storage, hash-binding into `prompt_version`.
- `categories.yaml` format (YAML loader vs TOML conversion per D2-22).
- Pilot-result inspection surface (terminal/`--json`/FR-Q5; full HTML packs are M3).
- Date-plausibility bounds refinement (Q-9) during the taxonomy sanity-check.

## Deferred Ideas

- `plan`/`review`/`apply`, collision resolution, metadata restoration (FR-P7), HTML review packs (FR-P2),
  Gate-2 placement approval UX, Time Machine folding (FR-C10 materialization) → Phase 4 (M3).
- Photo date-organization + companion pairing (FR-F*), Immich (FR-F3/OR-1) → Phase 5 (M4).
- `verify-archive`/`verify-drive`/`retire` + certificates → Phases 4/6.
- INGEST watcher, auto-apply policy, digest → Phase 7 (M6).
- Broad multi-model portability proof — M2 pins one model + documents the dependency; only the Ollama
  fallback proves the adapter isn't runtime-locked.
