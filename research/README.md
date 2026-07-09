# diskarchiver — Research Briefs

Full research briefs for every open question and undecided item in `SPEC.md`, expanded from
[`../RESEARCH-QUESTIONS.md`](../RESEARCH-QUESTIONS.md). Each brief follows one template:
**Question · Why it matters · Background/prior art · Sub-questions · Method · Deliverable ·
Decision rule/acceptance · Effort & risk.**

**Type** legend: **D** = design decision · **R** = empirical research · **B** = benchmark ·
**C** = config authoring.

## Index

### Part A — Tracked open questions (SPEC §18)
[`A-tracked-or-items.md`](A-tracked-or-items.md)

| ID | Title | Type | Gate |
|---|---|---|---|
| OR-1 | Near-duplicate photo strategy (Immich CLIP vs pHash) | R | M4 |
| OR-2 | Near-duplicate video / re-encodes | R | post-M5 |
| OR-3 | Containers & email stores | R/D | M1 → later |
| OR-4 | iPhoto/Aperture/Photos library extraction | R | M4 |
| OR-5 | Thumbnail sidecar cost/benefit | R/B | M2 |
| OR-6 | Local model selection & throughput validation | R/B | **M2 gate** |
| OR-7 | Sensitive-detection recall | R | M1 |
| OR-8 | Time Machine access mechanics | R | M1 |
| OR-9 | Legal/estate durability (2045 runbook) | R/D | stretch |

### B1 — Undecided thresholds & tuning parameters
[`B1-thresholds.md`](B1-thresholds.md)

| ID | Title | Type | Gate |
|---|---|---|---|
| Q-1 | Drive-health thresholds (per media_kind; optical separate) | R/B | M0 |
| Q-2 | Classification confidence threshold | D | M2 |
| Q-3 | Watcher auto-apply policy defaults | D | M6 |
| Q-4 | INGEST quiescence window | D/R | M6 |
| Q-5 | Watcher rescan / polling cadence | D | M6 |
| Q-6 | Pipeline concurrency & buffer tuning | B | M0/M1 |
| Q-7 | Album detection heuristic ("tight mtime window") | D | M3/M4 |
| Q-8 | LLM placement excerpt size (N KB) | D | M2 |
| Q-9 | Date-plausibility bounds | C/R | M2/M3 |
| Q-10 | Verification sample size & sweep cadence | D | M5/M6 |

### B2 — Configuration-seed completeness
[`B2-config-seeds.md`](B2-config-seeds.md)

| ID | Title | Type | Gate |
|---|---|---|---|
| Q-11 | `junk.yaml` coverage | C | M1 |
| Q-12 | `bundles.yaml` coverage | C | M1 |
| Q-13 | `categories.yaml` coverage | C | M2 |
| Q-14 | `sensitive.yaml` beyond seeds | C/R | M1 |
| Q-15 | Taxonomy finalization vs real data | C/D | **M2 gate** |

### B3 — Classification & LLM design gaps
[`B3-llm-design.md`](B3-llm-design.md)

| ID | Title | Type | Gate |
|---|---|---|---|
| Q-16 | Prompt design & `prompt_version` scheme | D/R | M2 |
| Q-17 | Structured-output reliability on small local models | R | M2 |
| Q-18 | Tier-2 batch sizing | D/B | M2 |
| Q-19 | Feedback-loop mechanics | D | M2+ |
| Q-20 | Tree/directory verdict propagation | D | M1/M2 |

### B4 — Platform-adapter unknowns
[`B4-platform-adapter.md`](B4-platform-adapter.md)

| ID | Title | Type | Gate |
|---|---|---|---|
| Q-21 | birthtime *setting* mechanism per OS | R | M3 |
| Q-22 | Windows read-only / write-protect | R/D | M6 |
| Q-23 | SMART over USB bridges | R | M0 |
| Q-24 | Non-macOS volume identity | R | M6 |
| Q-25 | `watchdog` on network-mounted destinations | R | M6 |

### B5 — Performance & scale validation
[`B5-performance.md`](B5-performance.md)

| ID | Title | Type | Gate |
|---|---|---|---|
| Q-26 | Read/hash/write throughput (NFR-3) | B | M0/M1 |
| Q-27 | Catalog performance at scale (NFR-4) | B | M1 |
| Q-28 | Multi-volume scaling (NFR-13) | B | M1 |

### B6 — Data-model & mechanism details
[`B6-data-model.md`](B6-data-model.md)

| ID | Title | Type | Gate |
|---|---|---|---|
| Q-29 | Merkle tree_hash with unreadable members | D | M1/M3 |
| Q-30 | In-scan inode-reuse detection for Time Machine | R | M1 |
| Q-31 | Catalog snapshot mechanism (live WAL DB) | D | M0/M1 |
| Q-32 | Symlink/hardlink handling at placement | D | M3 |

### B7 — Deferred deployment decisions
[`B7-deferred-deployment.md`](B7-deferred-deployment.md)

| ID | Title | Type | Gate |
|---|---|---|---|
| Q-33 | Immich host & opt-in | D | M4 (optional) |
| Q-34 | Destination FS choice for runtime mount | D/R | M1 |

## Suggested sequencing

1. **Before M0:** Q-1, Q-6, Q-23, Q-31 — scan safely.
2. **Before M1:** Q-11–Q-14, OR-7, OR-8, Q-29, Q-30, Q-34 — disposition + ingest.
3. **M2 gate (largest cluster):** OR-6, OR-5, Q-2, Q-8, Q-9, Q-13, Q-15, Q-16–Q-20.
4. **Before M3:** Q-7, Q-10, Q-21, Q-32 — placement/apply/verify.
5. **Before M4:** OR-1, OR-4, Q-33 + Live-Photo ContentIdentifier validation.
6. **Before M6:** Q-3, Q-4, Q-5, Q-25, Q-22, Q-24 — watcher + portability.
7. **Post-M5 / stretch:** OR-2, OR-9.
