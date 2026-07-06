---
phase: 01-walking-skeleton
plan: 03
subsystem: drive-identity
tags: [python, click, sqlite, identity, fs-signature, contradiction, attach, tdd, safety]

# Dependency graph
requires:
  - "01-01: Platform ABC + macOS adapter (VolumeIdentity incl uuid/hw_serial/capacity/free), WAL catalog (drives.mount_point/attached_at/volume_uuid/fs_signature), events.emit()"
  - "01-02: thin scan pipeline + wired register/attach/scan/status; persisted mount_point binding that scan resolves against"
provides:
  - "identity.fs_signature — canonical fstype|label|hw_serial|capacity fallback identity for no-UUID media (FR-D1/G-1)"
  - "identity.propose_match — ranks exact volume_uuid above fs_signature; a contradicting stored UUID rules out the fallback; None => create-new (FR-D3)"
  - "identity.detect_contradiction — UUID/capacity(±10%)/fs_type mismatch flags reformat/swap (FR-D3a)"
  - "attach: full D-02 confirm/correct/new flow + --confirm scripting bypass; contradiction gate blocks and preserves the existing binding; persists mount_point+attached_at; emits attach/attach-blocked events"
  - "register: mandatory non-empty physical description (FR-D1) via reusable create_drive() that stores the canonical fs_signature"
affects: [01-04, 01-05, 01-06, 01-07]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Identity is a proposal only — never trusted, never silently resolved; the human decision (confirm/correct/new) is authoritative and recorded in events (FR-D3)"
    - "A stored non-NULL volume_uuid that differs positively rules a record out of the fs_signature fallback (a reused label never resolves, G-1)"
    - "Contradiction gate commits an audit-only attach-blocked event but never touches drives.mount_point (binding preserved on conflict, FR-D3a)"
    - "create_drive() is the single insert path shared by register and the attach 'new' branch (one fs_signature definition, one uniqueness rule)"

key-files:
  created:
    - src/diskarchiver/identity.py
    - tests/unit/test_identity.py
    - tests/integration/test_register.py
    - tests/integration/test_attach.py
  modified:
    - src/diskarchiver/commands/attach.py
    - src/diskarchiver/commands/register.py

key-decisions:
  - "fs_signature is canonical 4-part fstype|label|hw_serial|capacity in identity.py; register now stores it (was a 3-part signature in 01-02) so propose_match can match no-UUID media"
  - "capacity contradiction uses a 10% relative tolerance — absorbs GB-vs-GiB reporting (~6.9%) and slack space, while still catching a size-class swap (>=50%); UUID and fs_type mismatches are exact"
  - "attach is interactive (confirm/correct/new) whenever --confirm is absent; --confirm <slug> is the scripting bypass (D-02). No isatty() gate, so CliRunner input drives the interactive branches"

requirements-completed: [FR-D1, FR-D3, FR-D3a]

# Metrics
duration: ~6min
completed: 2026-07-06
---

# Phase 1 Plan 03: Mandatory Drive Identification Summary

**An identity module (`fs_signature` fallback + UUID-over-signature `propose_match` + reformat/swap `detect_contradiction`) driving the full D-02 attach flow — confirm/correct/new (or `--confirm` for scripting), a contradiction gate that blocks and preserves the existing binding, a persisted mount-point binding that `scan` resolves+gates on, and a mandatory physical description at register — all covered by green unit + integration tests.**

## Performance

- **Duration:** ~6 min
- **Completed:** 2026-07-06
- **Tasks:** 2
- **Files:** 4 created, 2 modified

## Accomplishments

- **Identity matching + contradiction detection (Task 1, TDD):** `identity.py` provides `fs_signature(identity)` (stable `fstype|label|hw_serial|capacity`, NULL parts render empty), `propose_match(identity, catalog_drives)` (exact non-NULL `volume_uuid` wins outright; else best `fs_signature`; a stored UUID that *differs* from the observed one disqualifies the signature fallback so a reused label never resolves, G-1; else `None` → create-new), and `detect_contradiction(identity, drive_record)` (stored non-NULL UUID differs, capacity differs beyond a 10% tolerance, or fs_type differs → `Contradiction`). 10 unit tests cover UUID-ranks-above-signature, no-UUID fs_signature fallback (never auto-creates), reused-label-different-UUID non-match, each mismatch producing a contradiction, and GB-vs-GiB tolerance.
- **Full attach flow + mandatory description + scan gate (Task 2):** `attach` obtains identity via the adapter, and unless `--confirm <slug>` is supplied (scripting bypass, D-02) presents the proposed match + identity signals (VolumeUUID/label/fs/capacity) and makes the human **confirm / correct / new** (`new` registers a fresh drive inline via the shared `create_drive`). Before binding it runs `detect_contradiction`; on a reformat/swap it BLOCKS, emits an audit-only `attach-blocked` event, and leaves any existing `drives.mount_point` UNCHANGED (FR-D3a). On a confirmed, non-contradictory identity it attempts a best-effort RO remount (records `enforced_by`, R-OQ3), PERSISTS `mount_point`+`attached_at` (B1), and emits an `attach` event with the decision + `enforced_by` (FR-R2). `register` now refuses an empty/whitespace physical description (FR-D1) via the reusable `create_drive`, which stores the canonical fs_signature. `scan` already resolved+gated on the persisted binding (01-02) and is verified by new tests.
- **Verification:** `tests/unit/test_identity.py` (10) + `tests/integration/test_register.py` (2) + `tests/integration/test_attach.py` (7) all green; full suite `uv run pytest -m "not slow and not hardware"` = **49 passed**; ruff clean.

## Task Commits

1. **Task 1 (RED): failing identity matching + contradiction tests** — `63bf563` (test)
2. **Task 1 (GREEN): identity matching + contradiction detection** — `6d997ac` (feat)
3. **Task 2: full attach flow + mandatory desc + scan binding gate** — `fac769e` (feat)

**Plan metadata:** (this docs commit)

## Files Created/Modified

- `src/diskarchiver/identity.py` — `fs_signature`, `propose_match`, `detect_contradiction`, `Match`/`Contradiction` dataclasses
- `src/diskarchiver/commands/attach.py` — full confirm/correct/new flow, contradiction gate, persisted binding, events
- `src/diskarchiver/commands/register.py` — mandatory-description enforcement + reusable `create_drive` storing the canonical fs_signature
- `tests/unit/test_identity.py` — matching/ranking + contradiction unit tests
- `tests/integration/test_register.py` — empty-description refusal + identity/free-space/signature persisted
- `tests/integration/test_attach.py` — `--confirm`, confirm/correct/new, contradiction-blocks-and-preserves-binding, scan-resolves-from-binding, scan-refuses-without-binding

## Decisions Made

- `fs_signature` is the canonical 4-part `fstype|label|hw_serial|capacity` in `identity.py`. Plan 01-02's `register` had a 3-part signature (`fs_type|label|capacity`); it now uses the canonical one so `propose_match` can match no-UUID media. Fresh M0 catalogs make this a non-migration change.
- Capacity contradiction uses a **10% relative tolerance**. The unit test asserts 64 GB vs 64 GiB (~6.9% apart) must NOT trip the reformat detector; 5% (my first cut) failed that case, and 10% still catches a genuine size-class swap (≥50% apart). UUID and fs_type mismatches remain exact.
- `attach` is interactive (confirm/correct/new) whenever `--confirm` is absent — no `isatty()` gate, so `CliRunner(input=...)` can drive every branch and a real scripted pipe still works via `--confirm`.

## Deviations from Plan

### Auto-fixed / necessary adjustments

**1. [Rule 3 - Blocking] register's stored fs_signature aligned to the canonical definition**
- **Found during:** Task 2
- **Issue:** `register` (01-02) wrote a 3-part signature (`fs_type|label|capacity`); `propose_match`'s fs_signature fallback compares against the stored value, so a 3-part stored signature could never equal the 4-part observed one — the no-UUID fallback path would silently never match.
- **Fix:** Introduced `create_drive()` in `register.py` that stores `identity.fs_signature(...)` (4-part), used by both `register` and the attach `new` branch.
- **Files modified:** `src/diskarchiver/commands/register.py`, `src/diskarchiver/commands/attach.py`
- **Commit:** `fac769e`

**2. [In-scope] register event split into register + register-path**
- **Found during:** Task 2
- **Issue:** The `path` detail belonged to the command wrapper, not the shared insert; `create_drive` (also called by attach-new) should not assume a path.
- **Fix:** `create_drive` emits the `register` event (identity detail); `register.run` additionally emits a `register-path` event with the source path. No behavior regression.

### Not modified
- `src/diskarchiver/commands/scan.py` and `src/diskarchiver/platform/macos.py` are listed in the plan's `files_modified` but needed **no change**: `scan` already resolves solely from the persisted `drives.mount_point` and refuses without it (01-02), and the macOS adapter already returns `hw_serial` + `capacity` for `fs_signature`. Both are covered by the new `test_attach.py` binding tests.

## Authentication Gates

None.

## Threat Surface Notes

- All plan `<threat_model>` mitigations are implemented and tested. T-03-01 (spoofing a wrong/contradicted identity): confirm/correct/new is mandatory (never silent); `detect_contradiction` blocks reformat/swap and does not overwrite the binding (`test_attach_contradiction_blocks_and_preserves_binding`). T-03-02 (scanning the wrong path): `scan` resolves ONLY from the persisted binding and refuses without one (`test_scan_refuses_without_confirmed_binding`). T-03-03 (repudiation): every decision + `enforced_by` is emitted to `events`, including blocked attempts (`attach-blocked`). T-03-04 (RO-mount): best-effort, `enforced_by` recorded, warn-and-proceed (accepted; NFR-1 code-level audit is Plan 01-06). No new trust boundaries or security surface beyond the plan's register.

## Next Phase Readiness

- Plan 01-04 (health/SMART) and 01-06 (no-write audit) build on the recorded `enforced_by` and the attach event stream. The identity module is the seam later plans reuse for multi-volume-per-device matching and resume-time re-identification.

## Self-Check: PASSED

- All 4 created + 2 modified files verified present on disk.
- All three task commits verified in `git log`: `63bf563`, `6d997ac`, `fac769e`.
- Plan verification: 49 tests pass (`-m "not slow and not hardware"`); ruff clean; acceptance greps satisfied (propose_match/detect_contradiction/fs_signature present; attach references propose_match|contradiction|emit; scan references mount_point; test_attach exercises confirm/correct/new).

---
*Phase: 01-walking-skeleton*
*Completed: 2026-07-06*
