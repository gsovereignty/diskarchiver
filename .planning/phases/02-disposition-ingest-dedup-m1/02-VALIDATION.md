---
phase: 2
slug: disposition-ingest-dedup-m1
status: draft
nyquist_compliant: true
wave_0_complete: false
created: 2026-07-07
---

# Phase 2 — Validation Strategy

> Per-phase validation contract for feedback sampling during execution.
> Source: `02-RESEARCH.md` §"Validation Architecture". Per-task map is populated by the planner.

---

## Test Infrastructure

| Property | Value |
|----------|-------|
| **Framework** | pytest (per CLAUDE.md §7.2 locked stack; established in Phase 1) |
| **Config file** | `pyproject.toml` (existing) |
| **Quick run command** | `uv run pytest -q -m "not slow and not hardware and not benchmark"` |
| **Full suite command** | `uv run pytest` |
| **Estimated runtime** | Unit/integration tier fast (<60s); perf/scale gates gated behind the `benchmark` marker |

---

## Sampling Rate

- **After every task commit:** Run `uv run pytest -q` (scoped to touched module where possible)
- **After every plan wave:** Run `uv run pytest`
- **Before `/gsd-verify-work`:** Full suite must be green
- **Max feedback latency:** ~60 seconds (unit tier); perf/scale gates (NFR-3/4/13) run as marked benchmark tests, not on every commit

---

## Per-Task Verification Map

> One row per plan: each plan's tasks all carry `<automated>` verify (Nyquist-compliant); the
> command below is the plan's primary automated gate. Waves reflect the corrected dependency graph
> (see 02-PLAN-OUTLINE.md). Every task in every plan has an `<automated>` command or a Wave-0 stub —
> no task relies on manual-only verification.

| Plan | Wave | Requirement(s) | Primary automated command |
|------|------|----------------|---------------------------|
| 02-01 | 1 | FR-D4, NFR-4 | `uv run python -c "…migrations.apply; assert SCHEMA_VERSION==2; assert M1 tables+views present"` (full one-liner in 02-01-PLAN `<verify>`) |
| 02-02 | 1 | FR-S6, FR-S7 | `uv run python -c "…tomllib load junk.toml/bundles.toml; assert keys; assert *.yaml removed"` (full one-liner in 02-02-PLAN `<verify>`) |
| 02-03 | 2 | NFR-4, NFR-13 | `uv run pytest -q tests/integration/test_fixtures_smoke.py -x` |
| 02-04 | 2 | FR-C9, FR-S6 | `uv run pytest tests/unit/test_junk.py tests/unit/test_disposition.py -x` |
| 02-05 | 2 | FR-S7, FR-S8 | `uv run pytest tests/unit/test_treehash.py tests/unit/test_bundles.py tests/unit/test_containers.py -q` |
| 02-06 | 2 | FR-S11 | `uv run pytest tests/unit/test_sensitive.py -x -q` |
| 02-07 | 2 | FR-S12 | `uv run pytest tests/unit/test_time_machine.py -x -q` |
| 02-08 | 2 | FR-I7, FR-I8, NFR-10 | `uv run pytest tests/unit/test_preflight_probes.py tests/integration/test_preflight_dest.py -x` |
| 02-09 | 3 | FR-I1, FR-I2, FR-I3, FR-I4 | `uv run pytest tests/unit/test_cas_store.py tests/unit/test_cas_tee.py tests/unit/test_cas_cleanup.py -x` |
| 02-10 | 3 | FR-C9, FR-R4 | `uv run pytest tests/unit/test_dir_decisions.py -x -q` |
| 02-11 | 3 | FR-I6, NFR-5 | `uv run pytest tests/unit/test_snapshot.py -x` |
| 02-14 | 3 | FR-Q1, FR-Q2, FR-Q3 | `uv run pytest tests/integration/test_dedup.py tests/unit/test_dedup_reports.py -x -q` |
| 02-12 | 4 | FR-D4, FR-R4, FR-S9 | `uv run pytest -q tests/unit/test_capture_pipeline.py tests/integration/test_capture_command.py` |
| 02-13 | 5 | FR-I1, FR-I2, FR-I5, FR-D4 | `uv run pytest -q tests/integration/test_ingest.py tests/chaos/test_ingest_resume.py` |
| 02-15 | 6 | NFR-4, NFR-13, FR-S9 | `uv run pytest -q -m "not benchmark" tests/integration/test_multivolume.py tests/integration/test_m1_gate.py::test_capture_emits_per_scan_summary` (benchmark gates run explicitly) |

*Status legend: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky — tracked during execution.*

---

## Wave 0 Requirements

> Fixture/harness groundwork. Wave 0 executes later (during the phase run, not at plan time) —
> `wave_0_complete: false`. 02-03 is the fixture-authoring plan that satisfies these:
- [ ] Fixture corpus: synthetic multi-drive catalog (duplicates across drives, junk trees, OS/app trees, an ad-hoc backup tree, a Time Machine `Backups.backupdb` layout, sensitive artifacts) for disposition + dedup + perf tests
- [ ] `tests/conftest.py` extensions — CAS/destination tmpdir fixtures + a preflight-capable APFS-like tmp mount (or capability-mocked)
- [ ] Scale-gate benchmark harness (10-drive / 10M-row synthetic) behind a `pytest.mark` so it is opt-in, for NFR-4 `dupes` <30 s and NFR-13 ≤1.3× scaling

---

## Manual-Only Verifications

| Behavior | Requirement | Why Manual | Test Instructions |
|----------|-------------|------------|-------------------|
| ≥3 real drives capture+classify+stage concurrently, near-linear scaling | NFR-13 | Requires real multi-drive hardware carousel | Attach ≥3 drives, run concurrent `capture`, compare wall-clock to ≤1.3× slowest |
| `preflight-dest` passes on the user's real APFS runtime mount | FR-I7, NFR-10 | Requires the physical destination volume | Run `preflight-dest` against the actual external APFS SSD |
| Sensitive recall on a real corpus | FR-S11 | Real wallet/key artifacts needed to confirm recall | Seed a drive with the named-tool artifacts; confirm all force-kept + placed in sensitive/ |

*Automated equivalents (fixture-based) cover the logic; these confirm on real hardware/corpus. All are recorded as end-of-phase human-checks in 02-15.*

---

## Validation Sign-Off

- [x] All tasks have `<automated>` verify or Wave 0 dependencies
- [x] Sampling continuity: no 3 consecutive tasks without automated verify
- [x] Wave 0 covers all MISSING references (02-03 fixtures)
- [x] No watch-mode flags
- [x] Feedback latency < 60s (unit tier)
- [x] `nyquist_compliant: true` set in frontmatter

**Approval:** approved 2026-07-07
