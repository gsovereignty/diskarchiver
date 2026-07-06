---
phase: 1
slug: walking-skeleton
status: draft
nyquist_compliant: false
wave_0_complete: false
created: 2026-07-06
---

# Phase 1 — Validation Strategy

> Per-phase validation contract for feedback sampling during execution.
> Derived from the Validation Architecture section of `01-RESEARCH.md`.

---

## Test Infrastructure

| Property | Value |
|----------|-------|
| **Framework** | pytest (latest, via `uv add --dev pytest`) |
| **Config file** | `pyproject.toml` (`[tool.pytest.ini_options]`) — Wave 0 installs |
| **Quick run command** | `uv run pytest -q -m "not slow and not hardware"` |
| **Full suite command** | `uv run pytest` |
| **Estimated runtime** | ~30 seconds (quick); hardware/throughput tests are `-m hardware`, run manually against real drives |

---

## Sampling Rate

- **After every task commit:** Run `uv run pytest -q -m "not slow and not hardware"`
- **After every plan wave:** Run `uv run pytest`
- **Before `/gsd-verify-work`:** Full suite must be green (hardware-marked tests validated manually on a real drive)
- **Max feedback latency:** 30 seconds

---

## Per-Task Verification Map

> Populated by the planner per task. Rows below are the requirement-level skeleton the planner must
> refine into `{N}-PP-TT` task IDs. Test types: unit (pure core), integration (real SQLite / temp
> tree), hardware (real drive — manual), code-audit (source assertion, e.g. no-write-syscall).

| Task ID | Plan | Wave | Requirement | Secure Behavior | Test Type | Automated Command | File Exists | Status |
|---------|------|------|-------------|-----------------|-----------|-------------------|-------------|--------|
| TBD | 01 | 0 | infra | test harness green | integration | `uv run pytest -q` | ❌ W0 | ⬜ pending |
| TBD | — | — | FR-S1/S2 | BLAKE3-256 computed for every regular file | integration | `uv run pytest -q tests/test_scan.py` | ❌ W0 | ⬜ pending |
| TBD | — | — | NFR-1 | no write syscall targets a source path | code-audit | `uv run pytest -q tests/test_no_source_write.py` | ❌ W0 | ⬜ pending |
| TBD | — | — | FR-S3/NFR-2 | kill -9 mid-scan resumes, no dup rows | integration | `uv run pytest -q -m slow tests/test_resume.py` | ❌ W0 | ⬜ pending |
| TBD | — | — | FR-D1/D2/D3/D3a | scan refuses without confirmed attach; identity contradiction blocks | integration | `uv run pytest -q tests/test_identity.py` | ❌ W0 | ⬜ pending |
| TBD | — | — | FR-D5/NFR-3 | SMART fault / read-error storm flags `suspect`; `--accept-risk` resumes | integration | `uv run pytest -q tests/test_health.py` | ❌ W0 | ⬜ pending |
| TBD | — | — | FR-R1/R2 | mutating ops JSONL-logged + `events` row | integration | `uv run pytest -q tests/test_events.py` | ❌ W0 | ⬜ pending |
| TBD | — | — | NFR-3 (throughput) | ≥250 MB/s USB3 SSD, 2 drives concurrent | hardware (manual) | `uv run pytest -m hardware tests/test_throughput.py` | ❌ W0 | ⬜ pending |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky*

---

## Wave 0 Requirements

- [ ] `pyproject.toml` — pytest config + markers (`slow`, `hardware`) registered
- [ ] `tests/conftest.py` — shared fixtures: temp catalog (in-memory + file WAL), fake source tree, fake platform adapter
- [ ] `uv add --dev pytest ruff` — framework install (none currently present)
- [ ] Fake `Platform` adapter fixture so identity/SMART/RO-mount paths are testable without real hardware

---

## Manual-Only Verifications

| Behavior | Requirement | Why Manual | Test Instructions |
|----------|-------------|------------|-------------------|
| Sustained ≥250 MB/s per drive, 2 drives concurrent | NFR-3 | Requires two real USB3 SSDs; throughput not reproducible in CI | Attach two SSDs, run `scan` on both, observe sustained MB/s in status/progress |
| `diskutil mount readOnly` actually enforced | NFR-1 (secondary) | macOS RO-mount is advisory; needs real volume + auto-mounter interaction | Attach real FAT32/exFAT/APFS/DVD, confirm attach event records `enforced_by` |
| Real SMART fault at attach flags `suspect` | FR-D5 | Needs `smartctl` installed + a drive reporting prefail | `brew install smartmontools`; attach a suspect drive, confirm `suspect` + `--accept-risk` gate |

---

## Validation Sign-Off

- [ ] All tasks have `<automated>` verify or Wave 0 dependencies
- [ ] Sampling continuity: no 3 consecutive tasks without automated verify
- [ ] Wave 0 covers all MISSING references (pytest install, conftest fixtures)
- [ ] No watch-mode flags
- [ ] Feedback latency < 30s
- [ ] `nyquist_compliant: true` set in frontmatter

**Approval:** pending
