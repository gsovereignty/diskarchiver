---
phase: 2
slug: disposition-ingest-dedup-m1
status: draft
nyquist_compliant: false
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
| **Quick run command** | `uv run pytest -q` |
| **Full suite command** | `uv run pytest` |
| **Estimated runtime** | ~ TBD (planner to refine; Phase-1 suite is fast) |

---

## Sampling Rate

- **After every task commit:** Run `uv run pytest -q` (scoped to touched module where possible)
- **After every plan wave:** Run `uv run pytest`
- **Before `/gsd-verify-work`:** Full suite must be green
- **Max feedback latency:** ~60 seconds (unit tier); perf/scale gates (NFR-3/4/13) run as marked benchmark tests, not on every commit

---

## Per-Task Verification Map

> Populated by the planner from PLAN.md tasks. Every task maps to a requirement + an automated command or a Wave-0 test stub.

| Task ID | Plan | Wave | Requirement | Threat Ref | Secure Behavior | Test Type | Automated Command | File Exists | Status |
|---------|------|------|-------------|------------|-----------------|-----------|-------------------|-------------|--------|
| _pending planner_ | | | | | | | | | ⬜ pending |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

---

## Wave 0 Requirements

> Planner to enumerate. Anticipated from RESEARCH.md:
- [ ] Fixture corpus: synthetic multi-drive catalog (duplicates across drives, junk trees, OS/app trees, an ad-hoc backup tree, a Time Machine `Backups.backupdb` layout, sensitive artifacts) for disposition + dedup + perf tests
- [ ] `tests/conftest.py` extensions — CAS/destination tmpdir fixtures + a preflight-capable APFS-like tmp mount (or capability-mocked)
- [ ] Scale-gate benchmark harness (10-drive / 10M-row synthetic) behind a `pytest.mark` so it is opt-in, for NFR-4 `dupes` <30 s and NFR-13 ≤1.3× scaling

*If none: "Existing infrastructure covers all phase requirements."*

---

## Manual-Only Verifications

| Behavior | Requirement | Why Manual | Test Instructions |
|----------|-------------|------------|-------------------|
| ≥3 real drives capture+classify+stage concurrently, near-linear scaling | NFR-13 | Requires real multi-drive hardware carousel | Attach ≥3 drives, run concurrent `capture`, compare wall-clock to ≤1.3× slowest |
| `preflight-dest` passes on the user's real APFS runtime mount | FR-I7, NFR-10 | Requires the physical destination volume | Run `preflight-dest` against the actual external APFS SSD |
| Sensitive recall on a real corpus | FR-S11 | Real wallet/key artifacts needed to confirm recall | Seed a drive with the named-tool artifacts; confirm all force-kept + placed in sensitive/ |

*Automated equivalents (fixture-based) cover the logic; these confirm on real hardware/corpus.*

---

## Validation Sign-Off

- [ ] All tasks have `<automated>` verify or Wave 0 dependencies
- [ ] Sampling continuity: no 3 consecutive tasks without automated verify
- [ ] Wave 0 covers all MISSING references
- [ ] No watch-mode flags
- [ ] Feedback latency < 60s (unit tier)
- [ ] `nyquist_compliant: true` set in frontmatter

**Approval:** pending
