---
phase: 3
slug: classification-m2
status: planned
nyquist_compliant: true
wave_0_complete: false
created: 2026-07-07
updated: 2026-07-07
---

# Phase 3 — Validation Strategy

> Per-phase validation contract for feedback sampling during execution.

---

## Test Infrastructure

| Property | Value |
|----------|-------|
| **Framework** | pytest ≥8.0 `[VERIFIED: pyproject.toml]` |
| **Config file** | `pyproject.toml` `[tool.pytest.ini_options]`, `testpaths=["tests"]`, `slow` marker present |
| **Quick run command** | `pytest -m "not slow" -x` |
| **Full suite command** | `pytest` |
| **Estimated runtime** | quick ~20–30 s (pure functions + mock provider); full adds slow two-adapter parity IT, coverage harness, pilot IT (needs real models) |

---

## Sampling Rate

- **After every task commit:** `pytest -m "not slow" -x` (mock-provider + pure-function suites)
- **After every plan wave:** `pytest` (adds slow coverage harness + two-adapter parity IT where models present)
- **Before `/gsd-verify-work`:** full suite green **and** the pilot artifact (reliability curve + tokens/s + NFR-7 projection + D3-10 bars) reviewed
- **Max feedback latency:** ~30 s (quick run)

---

## Per-Task Verification Map

| Task ID | Plan | Wave | Requirement | Threat Ref | Secure Behavior | Test Type | Automated Command | File Exists | Status |
|---------|------|------|-------------|------------|-----------------|-----------|-------------------|-------------|--------|
| 03-01-01 | 01 | 1 | FR-C1/C2 | T-3-05, T-3-SC | Config loads via fail-closed loader; zero new dep | smoke | `python -c "from diskarchiver.config import load_rule_pack; load_rule_pack('categories')"` | ❌ W0 (config) | ⬜ pending |
| 03-01-02 | 01 | 1 | FR-C1/C2 | — | Deterministic M1 fixture incl. sensitive/TM | fixture-smoke | build_m1_catalog assertion (inline) | ❌ W0 (fixture) | ⬜ pending |
| 03-02-01 | 02 | 2 | FR-C2 | T-3-05, T-3-06, T-3-03 | Closed-vocab guard; parameterized single-writer; no source read | unit | `pytest tests/unit/test_placement_rules.py -x` | ❌ W0 | ⬜ pending |
| 03-02-02 | 02 | 2 | FR-Q4 | T-3-03 | Read-only, no source read | unit | `pytest tests/unit/test_provenance.py -x` | ❌ W0 | ⬜ pending |
| 03-03-01 | 03 | 3 | FR-C2 | T-3-05, T-3-06 | Coverage % + no invented folder | integration | `pytest tests/integration/test_tier1_coverage.py -x` | ❌ W0 | ⬜ pending |
| 03-03-02 | 03 | 3 | FR-C1/C2 | T-3-05 | classify verb; unknown slug → ClickException | unit/CLI | `python -m diskarchiver.cli classify --help` | ❌ W0 | ⬜ pending |
| 03-03-03 | 03 | 3 | FR-C1 | T-3-06 | Nine top-level frozen; misfit→review (D3-13) | manual+smoke | taxonomy/config load assertion + human-check | n/a (human-check) | ⬜ pending |
| 03-04-01 | 04 | 2 | NFR-11 | T-3-02 | Config-selected provider; localhost-only; safe defaults | unit | `pytest tests/unit/test_llm_protocol.py -x` | ❌ W0 | ⬜ pending |
| 03-04-02 | 04 | 2 | FR-C4 | T-3-06 | One schema source → GBNF+JSON-schema; validator rejects OOV | unit | `pytest tests/unit/test_schema_and_retry.py -k "schema or validate" -x` | ❌ W0 | ⬜ pending |
| 03-04-03 | 04 | 2 | FR-C4/C5 | T-3-01, T-3-SC | Fenced injection; content-hashed prompt_version; ladder never drops/dupes | unit | `pytest tests/unit/test_prompt_version_supersede.py tests/unit/test_schema_and_retry.py -x` | ❌ W0 | ⬜ pending |
| 03-04-04 | 04 | 2 | NFR-11/FR-C3/C4 | T-3-02, T-3-05 | [llm]/[classify] TOML → Config via existing _overlay loader; real CLI path wired | unit | `pytest tests/unit/test_config_llm_sections.py -x` | ❌ W0 | ⬜ pending |
| 03-05-01 | 05 | 4 | FR-C3/C9 | T-3-04 | Sensitive/TM excluded (D3-04); placement remainder + ambiguous-tree selection; budget batches | unit | `pytest tests/unit/test_upstream_override_filter.py tests/unit/test_ambiguous_tree_selection.py -x` | ❌ W0 | ⬜ pending |
| 03-05-02 | 05 | 4 | FR-C9/C10 | T-3-04 | Tier-2 tree disposition CLASSIFY call (metadata-only) + keep-dominance propagation; no false skip | unit | `pytest tests/unit/test_tree_verdict_propagation.py -x` | ❌ W0 | ⬜ pending |
| 03-05-03 | 05 | 4 | FR-C3/C4/C5 | T-3-04, T-3-03, T-3-06, T-3-07, T-3-05 | CAS excerpt read (no source read); idempotent/resumable; keep-default; needs_review; dest string not path | unit | `pytest tests/unit/test_excerpt.py tests/unit/test_classification_idempotency.py -x` | ❌ W0 | ⬜ pending |
| 03-06-01 | 06 | 5 | FR-C8/NFR-7 | T-3-04 | Projection math; hard caps refuse oversized run | unit | `pytest tests/unit/test_run_estimator.py -x` | ❌ W0 | ⬜ pending |
| 03-06-02 | 06 | 5 | NFR-11 | T-3-SC, T-3-02 | Verify [ASSUMED] runtimes/models; localhost-only | checkpoint (blocking-human) | manual verification | n/a | ⬜ pending |
| 03-06-03 | 06 | 5 | NFR-11 | T-3-02, T-3-06 | Two adapters identical catalog effects; non-local host rejected | integration (slow) | `pytest tests/integration/test_two_adapter_parity.py -m slow` | ❌ W0 | ⬜ pending |
| 03-07-01 | 07 | 6 | NFR-7/FR-C4 | T-3-04 | D3-10 bars (ZERO unreviewed false-skips); D3-11 calibration; NFR-7 projection | integration | `pytest tests/integration/test_pilot_bars.py -x` | ❌ W0 | ⬜ pending |
| 03-07-02 | 07 | 6 | FR-C7 | T-3-01, T-3-SC | Capped deterministic exemplars; candidate rules human-gated | unit | `pytest tests/unit/test_feedback_miner.py -x` | ❌ W0 | ⬜ pending |
| 03-08-01 | 08 | 7 | FR-S10 | T-3-03 | CAS-read/destination-write only; no source read | unit | `pytest tests/unit/test_thumbnails.py -x` | ❌ W0 | ⬜ pending |
| 03-08-02 | 08 | 7 | FR-C6 | T-3-SC, T-3-02 | Verify vision model; OR-5 de-scope decision | checkpoint (blocking-human) | manual verification | n/a | ⬜ pending |
| 03-08-03 | 08 | 7 | FR-C6 | T-3-06, T-3-02 | vision-probe gated no-op; coarse+needs_review; sensitive/TM excluded | integration | `pytest tests/integration/test_vision_classify.py -x` | ❌ W0 | ⬜ pending |
| 03-09-01 | 09 | 8 | FR-Q5 | T-3-05 | JSON/CSV round-trip; parameterized filters; zero-dep | unit | `pytest tests/unit/test_export.py -x` | ❌ W0 | ⬜ pending |
| 03-09-02 | 09 | 8 | FR-Q5 | T-3-SC | Verify pyarrow before optional install | checkpoint (blocking-human) | manual verification | n/a | ⬜ pending |
| 03-09-03 | 09 | 8 | FR-Q5 | T-3-SC | Parquet behind optional dep; clean ClickException when absent | unit | `pytest tests/unit/test_export.py -k parquet -x` | ❌ W0 | ⬜ pending |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

**Sampling continuity check:** No 3 consecutive code-producing tasks lack an `<automated>` verify. The three blocking-human checkpoints (03-06-02, 03-08-02, 03-09-02) are supply-chain gates, each immediately preceded and followed by automated-verify tasks.

---

## Wave 0 Requirements

Wave 0 for this phase is **Plan 03-01** (config groundwork + fixtures) plus the first (test-first)
task of each feature plan. The following test files/fixtures are MISSING and are created by the
task that owns them (all tests are red until their implementation task turns them green):

- [ ] `tests/fixtures/catalog_m1.py` + `m1_catalog` conftest fixture — 03-01-02 (shared by all unit tests)
- [ ] `config/categories.toml` — 03-01-01 (FR-C2 seed)
- [ ] `tests/unit/test_placement_rules.py` — 03-02-01 (FR-C2)
- [ ] `tests/unit/test_provenance.py` — 03-02-02 (FR-Q4)
- [ ] `tests/integration/test_tier1_coverage.py` — 03-03-01 (FR-C2 ≥80%)
- [ ] `tests/unit/test_llm_protocol.py` — 03-04-01 (NFR-11, mock provider)
- [ ] `tests/unit/test_schema_and_retry.py` — 03-04-02/03 (FR-C4/Q-17)
- [ ] `tests/unit/test_prompt_version_supersede.py` — 03-04-03 (FR-C5)
- [ ] `tests/unit/test_config_llm_sections.py` — 03-04-04 (NFR-11/FR-C3 config wiring: [llm]/[classify] → Config)
- [ ] `tests/unit/test_upstream_override_filter.py` — 03-05-01 (D3-04, placement remainder select)
- [ ] `tests/unit/test_ambiguous_tree_selection.py` — 03-05-01 (FR-C9 ambiguous-tree select, M1-deferred default-keep)
- [ ] `tests/unit/test_tree_verdict_propagation.py` — 03-05-02 (FR-C9 Tier-2 disposition classify + Q-20 propagation)
- [ ] `tests/unit/test_excerpt.py` — 03-05-03 (FR-C3 CAS excerpt read, no source read)
- [ ] `tests/unit/test_classification_idempotency.py` — 03-05-03 (FR-C3/C5 placement run)
- [ ] `tests/unit/test_run_estimator.py` — 03-06-01 (FR-C8/NFR-7)
- [ ] `tests/integration/test_two_adapter_parity.py` — 03-06-03 (NFR-11, needs real models — slow)
- [ ] `tests/integration/test_pilot_bars.py` — 03-07-01 (D3-10/D3-11/NFR-7)
- [ ] `tests/unit/test_feedback_miner.py` — 03-07-02 (FR-C7)
- [ ] `tests/unit/test_thumbnails.py` — 03-08-01 (FR-S10)
- [ ] `tests/integration/test_vision_classify.py` — 03-08-03 (FR-C6)
- [ ] `tests/unit/test_export.py` — 03-09-01/03 (FR-Q5)
- [ ] Framework install: none — pytest already present.

The `llm/adapters/mock.py` provider (03-04-01) is the deterministic test double that lets the
entire Tier-2 machinery (03-04, 03-05, 03-07 unit/integration tiers) be validated with **no real
model**. Only the two-adapter parity IT (03-06-03), the pilot real-endpoint run (03-07-01
human-check), and the vision real run (03-08-03 human-check) require installed models.

---

## Manual-Only Verifications

| Behavior | Requirement | Why Manual | Test Instructions |
|----------|-------------|------------|-------------------|
| Taxonomy second-level fit vs real corpus | FR-C1/D3-12 | Requires human judgment on real data | Review `classify --coverage` taxonomy-fit report; adjust second-level folders; confirm ≥80% or accept shortfall |
| Pilot D3-10 acceptance (ZERO unreviewed false-skips, ≈90% placement) + D3-11 calibration + NFR-7 projection | NFR-7/FR-C4 | The M2 gate artifact; needs a labelled set + real endpoint + human review | Run `pilot` on the real endpoint; review bars, calibrated thresholds, projection |
| Two-adapter identical catalog effects | NFR-11 | Needs both real runtimes running | `pytest tests/integration/test_two_adapter_parity.py -m slow` with MLX + Ollama up |
| Vision OR-5 cost/benefit + keep/de-scope | FR-C6/FR-S10 | Requires measuring GB/hours/accuracy on real subset | Run `classify --vision` on EXIF-less subset; decide keep vs de-scope |
| Package/model legitimacy (mlx-lm, ollama tags, vision model, pyarrow) | NFR-11/FR-C6/FR-Q5 | Supply-chain gate; [ASSUMED] names must be human-verified | Verify on pypi.org / ollama.com before install (blocking-human checkpoints) |

Per `human_verify_mode=end-of-phase`, the non-supply-chain human verifications are deferred to
end-of-phase (`<human-check>` entries), not mid-plan checkpoints. The supply-chain gates remain
blocking-human per the package-legitimacy protocol (`security_enforcement=true`).

---

## Validation Sign-Off

- [x] All tasks have `<automated>` verify or a declared Wave 0 dependency
- [x] Sampling continuity: no 3 consecutive code tasks without automated verify
- [x] Wave 0 covers all MISSING references
- [x] No watch-mode flags
- [x] Feedback latency < 30 s (quick run)
- [x] `nyquist_compliant: true` set in frontmatter

**Approval:** approved 2026-07-07 (planner)
