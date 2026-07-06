---
phase: 1
slug: walking-skeleton
status: approved
nyquist_compliant: true
wave_0_complete: false
created: 2026-07-06
finalized: 2026-07-06
---

# Phase 1 — Validation Strategy

> Per-phase validation contract for feedback sampling during execution.
> Derived from the Validation Architecture section of `01-RESEARCH.md`; task IDs synced to the
> 7-plan / 16-task set after plan-checker verification passed (2026-07-06).

---

## Test Infrastructure

| Property | Value |
|----------|-------|
| **Framework** | pytest (latest, installed by 01-01 Task 1 via `uv add --dev pytest`) |
| **Config file** | `pyproject.toml` (`[tool.pytest.ini_options]`; markers: `slow`, `hardware`, `benchmark`) |
| **Quick run command** | `uv run pytest -q -m "not slow and not hardware"` |
| **Full suite command** | `uv run pytest` |
| **Estimated runtime** | ~30 seconds (quick); `hardware`/`benchmark` tests skip cleanly without real drives |

---

## Sampling Rate

- **After every task commit:** Run `uv run pytest -q -m "not slow and not hardware"`
- **After every plan wave:** Run `uv run pytest`
- **Before `/gsd-verify-work`:** Full suite must be green (`hardware`/`slow` tests validated manually against real drives / a real kill -9 run)
- **Max feedback latency:** 30 seconds

---

## Per-Task Verification Map

> Test types: unit (pure core), integration (real SQLite / temp tree via fixtures), slow (kill -9 chaos),
> code-audit (source assertion), hardware (real drive — manual). Automated commands are the task's
> `<verify><automated>` line; the quick-run command gates each commit regardless.

| Task ID | Plan | Wave | Requirement | Secure Behavior | Test Type | Automated Command | File Exists | Status |
|---------|------|------|-------------|-----------------|-----------|-------------------|-------------|--------|
| 01-01-01 | 01-01 | 1 | D-16 / infra | `--config` override honored; e2e RED asserted | integration (RED) | `uv run pytest -q tests/integration/test_skeleton_e2e.py; test $? -ne 0` | ❌ W0 | ⬜ pending |
| 01-01-02 | 01-01 | 1 | FR-D1, NFR-1 | WAL catalog; `UNIQUE(drive_id,path)`; single writer; 0 `scan_gen` | integration | `uv run pytest -q tests/unit/test_catalog.py` | ❌ W0 | ⬜ pending |
| 01-01-03 | 01-01 | 1 | FR-D1 | identity incl `free_bytes`; SMART tri-state; RO-mount best-effort | unit | `uv run pytest -q tests/unit/test_platform_macos.py` | ❌ W0 | ⬜ pending |
| 01-02-01 | 01-02 | 2 | FR-S1, FR-S2 | real `os.scandir` walk + real BLAKE3-256 via single writer | integration | `uv run pytest -q tests/unit/test_scan_pipeline.py` | ❌ W0 | ⬜ pending |
| 01-02-02 | 01-02 | 2 | FR-D1, FR-D2, FR-R1, FR-R2, NFR-1 | e2e GREEN; `--config` + `--slug` override; free-space + binding persisted | integration | `uv run pytest -q tests/integration/test_skeleton_e2e.py tests/integration/test_config_override.py` | ❌ W0 | ⬜ pending |
| 01-03-01 | 01-03 | 3 | FR-D3, FR-D3a | identity match + contradiction detection blocks | unit | `uv run pytest -q tests/unit/test_identity.py` | ❌ W0 | ⬜ pending |
| 01-03-02 | 01-03 | 3 | FR-D1, FR-D3a | attach persists binding; `scan` refuses without confirmed binding | integration | `uv run pytest -q tests/integration/test_attach_scan_gate.py` | ❌ W0 | ⬜ pending |
| 01-04-01 | 01-04 | 4 | FR-D5 | two-profile health monitor; SMART tri-state interpretation | unit | `uv run pytest -q tests/unit/test_health.py` | ❌ W0 | ⬜ pending |
| 01-04-02 | 01-04 | 4 | FR-D5 | SMART-at-attach flags `suspect`; `--accept-risk` waiver; halt only faulting drive | integration | `uv run pytest -q tests/integration/test_health_attach.py` | ❌ W0 | ⬜ pending |
| 01-05-01 | 01-05 | 5 | FR-S1 | NFC+raw path, birthtime, flags, symlink-safe walk | integration | `uv run pytest -q tests/unit/test_walk_fields.py` | ❌ W0 | ⬜ pending |
| 01-05-02 | 01-05 | 5 | FR-S5 | inline MIME + EXIF batch + text-encoding signals captured | integration | `uv run pytest -q tests/unit/test_content_signals.py` | ❌ W0 | ⬜ pending |
| 01-06-01 | 01-06 | 6 | FR-S3, FR-S4, NFR-2, NFR-9 | batched resume; read-error capture; `caffeinate -dims` wrap | integration | `uv run pytest -q tests/integration/test_resume.py` | ❌ W0 | ⬜ pending |
| 01-06-02 | 01-06 | 6 | FR-S3, NFR-1, NFR-2 | kill -9 mid-scan resumes, no dup rows; no write syscall to source | slow + code-audit | `uv run pytest -q -m slow tests/integration/test_chaos_resume.py tests/unit/test_no_source_write.py` | ❌ W0 | ⬜ pending |
| 01-07-01 | 01-07 | 7 | FR-R1 | fleet + per-drive status, table + `--json`, health banner | integration | `uv run pytest -q tests/integration/test_status.py` | ❌ W0 | ⬜ pending |
| 01-07-02 | 01-07 | 7 | FR-R2 | every mutating op writes an `events` row AND a JSONL line | integration | `uv run pytest -q tests/integration/test_audit_trail.py` | ❌ W0 | ⬜ pending |
| 01-07-03 | 01-07 | 7 | NFR-3 | ≥250 MB/s USB3 SSD, 2 drives concurrent; writer keeps up | hardware (manual) | `uv run pytest -m hardware tests/integration/test_throughput.py` | ❌ W0 | ⬜ pending |

*Status: ⬜ pending · ✅ green · ❌ red · ⚠️ flaky · File Exists flips to ✅ once 01-01 Task 1 installs the harness.*

---

## Wave 0 Requirements

- [ ] `pyproject.toml` — pytest config + markers (`slow`, `hardware`, `benchmark`) registered — **01-01 Task 1**
- [ ] `tests/conftest.py` — fixtures: `tmp_catalog` (file WAL), `fake_platform` (deterministic VolumeIdentity incl free_bytes / SMART=unavailable / birthtime), `synthetic_tree` (mixed sizes, NFD name, symlink, broken symlink), `CliRunner` — **01-01 Task 1**
- [ ] `uv add --dev pytest ruff` — framework install (none currently present) — **01-01 Task 1**

*Wave 0 is delivered inside 01-01 Task 1; `wave_0_complete` flips to `true` once that task's harness install is committed and green.*

---

## Manual-Only Verifications

| Behavior | Requirement | Why Manual | Test Instructions |
|----------|-------------|------------|-------------------|
| Sustained ≥250 MB/s per drive, 2 drives concurrent | NFR-3 | Requires two real USB3 SSDs; not reproducible in CI | Attach two SSDs, `scan` both, observe sustained MB/s (01-07 Task 3) |
| `diskutil mount readOnly` actually enforced | NFR-1 (secondary) | macOS RO-mount is advisory; needs real volume + auto-mounter | Attach real FAT32/exFAT/APFS/DVD; confirm attach event records `enforced_by` (R-OQ3) |
| Real SMART fault at attach flags `suspect` | FR-D5 | Needs `smartctl` installed + a drive reporting prefail | `brew install smartmontools`; attach a suspect drive; confirm `suspect` + `--accept-risk` gate (01-04 Task 2) |
| kill -9 mid-scan resumes on real hardware | FR-S3, NFR-2 | `slow` chaos test simulates it; a real large-drive run is the phase-gate proof (SPEC §15) | Start `scan` on a large real drive, `kill -9`, re-run `scan`, confirm no rework / no dup rows |

---

## Validation Sign-Off

- [x] All tasks have `<automated>` verify or Wave 0 dependencies
- [x] Sampling continuity: no 3 consecutive tasks without automated verify
- [x] Wave 0 covers all MISSING references (pytest install, conftest fixtures — 01-01 Task 1)
- [x] No watch-mode flags
- [x] Feedback latency < 30s
- [x] `nyquist_compliant: true` set in frontmatter

**Approval:** approved 2026-07-06 (plan-checker VERIFICATION PASSED; task IDs synced to the 7-plan set)
