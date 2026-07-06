# Walking Skeleton — diskarchiver

**Phase:** 1 (Walking Skeleton — M0)
**Generated:** 2026-07-06

## Capability Proven End-to-End

The archivist can `register` a real volume, `attach` it (identity confirmed), `scan` it read-only
so that BLAKE3-256 is computed and a `files` row with a non-NULL `hash` lands in a real WAL SQLite
catalog for at least one regular file, then see that drive and its byte count in `status` — with
no code path writing to the source.

This exercises the full stack: `click` CLI (D-01 flat verbs) → `Platform` adapter (macOS
`diskutil` identity) → real `os.scandir` walk → real `blake3` hash → single-writer WAL catalog →
`status` read query. The skeleton is delivered across two plans (01-01 foundation: scaffold +
catalog + adapter; 01-02 wiring: scan pipeline + commands → end-to-end GREEN) to keep each plan
within a safe context budget.

## Architectural Decisions

| Decision | Choice | Rationale |
|---|---|---|
| Language/runtime | Python 3.13 provisioned by `uv` (system is 3.11.6) | SPEC §7.2; `uv python install 3.13`, never rely on system `python3` |
| Packaging | `uv` project, PEP 621 `pyproject.toml`, `[project.scripts] diskarchiver = "diskarchiver.cli:main"`, `uv tool install .` | SPEC §7.2; identical install story cross-OS |
| Catalog | stdlib `sqlite3`, WAL, raw SQL, no ORM, `autocommit=False` | DD-1, SPEC §7.2/§10; single source of truth |
| Catalog uniqueness | `UNIQUE(drive_id, path)` (one latest-observation row); generation carried by `scan_id` on the `scans` row | R-OQ1 (supersedes D-13's literal `scan_gen` key); keeps SPEC §10 `v_unaccounted`/dedup shape |
| `files` columns | Full SPEC §10 column set created now. **M0 in-scope, populated in Plan 01-05:** `mime`, `kind`, `exif`, `path_raw` (FR-S5/FR-S1 signals). **Created NULL, populated M1+:** `tree_instance_id`, `companion_group`, `bundle_root`, `missing_since_scan_id` | R-OQ2 + checker W4; Phase 2 extends, never migrates |
| Attachment binding | Persisted on the `drives` row via M0 additive columns `mount_point` + `attached_at`; `attach` writes the confirmed mount-point→drive binding, `scan <slug>` resolves its target path from it (refuses without it) | FR-D3a; a separate `scan` process cannot trust an ambient mount — the binding must persist between CLI invocations |
| Drive identity fields | `drives` also gains M0 additive `free_bytes` (FR-D1 free space) alongside §10's `capacity_bytes`; captured by the adapter `volume_identity()` at register | FR-D1 requires capacity AND free space |
| Concurrency | One dedicated writer thread + bounded queue for the whole process; per-drive reader pipelines via `ThreadPoolExecutor`; global blake3 hash pool | B5/Q-28, SPEC §11.1; SQLite has exactly one writer even in WAL |
| Resume | Catalog-as-checkpoint (no cursor artifact); commit batch (500 files / 5 s) = checkpoint; re-walk skips `scan_id=current AND hash IS NOT NULL` | D-13 intent via R-OQ1, D-14, SPEC §10.2 |
| Hashing | `blake3.update_mmap(path, max_threads=AUTO)` for files ≥ cutoff; single-thread below | DD-4, B5/Q-26 |
| Platform boundary | Single `Platform` ABC (identity / RO-mount / SMART / birthtime); pure-portable core never calls `diskutil`/`smartctl` directly | DD-11; macOS complete in M0, Linux/Windows skeletal |
| Source immutability | Code-level no-write guarantee is PRIMARY; `diskutil mount readOnly` is advisory best-effort (`enforced_by='code-only'` on failure) | NFR-1, DD-5, R-OQ3, B4/Q-22 |
| Config | One TOML (`./diskarchiver.toml`, `--config <path>` override wired at the CLI group) exposing catalog path + health profiles + pipeline params; researched defaults baked in so it runs with no file | D-15, D-16 |
| Migrations | Hand-rolled `PRAGMA user_version`, forward-only | SPEC §10.4, §7.2 |
| CLI / UX | `click` 8.x; plain aligned table + `--json` (no `rich`/TUI); progress bars on TTY with non-TTY periodic-line fallback; user-editable slug via `--slug` | D-01, D-03, D-05, D-06 |

## Stack Touched in Phase 1

- [x] Project scaffold (`uv` package, `pyproject.toml`, `ruff`, `pytest` markers `slow`/`hardware`/`benchmark`)
- [x] Routing — `click` command group with a top-level `--config` option + flat verbs `register`/`attach`/`scan`/`status` (D-01/D-16)
- [x] Database — real WAL SQLite: `register`/`scan` write rows, `status` reads them; attachment binding persisted on `drives`
- [x] Real work wired end-to-end — `os.scandir` walk + real `blake3` hash of a real file, one hashed `files` row
- [x] Local full-stack run command — `uv run diskarchiver register <path> "<desc>" --slug <slug> && uv run diskarchiver attach <path> --confirm <slug> && uv run diskarchiver scan <slug> && uv run diskarchiver status`

## Out of Scope (Deferred to Later Slices, within this same phase or later phases)

Within Phase 1 (later plans build these on the skeleton, without changing the decisions above):
- Full FR-D3/D3a interactive identity confirm/correct/new + contradiction blocking → Plan 01-03
- Two-profile drive-health monitor, SMART-at-attach, `--accept-risk` waiver, `suspect` halt → Plan 01-04
- Full FR-S1 walk fidelity + inline FR-S5 content signals (MIME/EXIF/encoding) → Plan 01-05
- Kill-9 resume hardening, per-file read-error manifest, no-source-write audit, `caffeinate` wrap → Plan 01-06
- Full `status` dashboard (health banner, `--json`, per-drive view), JSONL audit sink, throughput benchmark → Plan 01-07

Deferred to later phases (explicitly not litigated in Phase 1): disposition/keep-skip (FR-C9, M1),
CAS/`ingest` (FR-I*, M1), dedup queries (FR-Q*, M1), nightly catalog snapshot (FR-I6, M1),
classification (M2), archive materialization (M3), `watch` (M6), full Linux/Windows adapter parity (M6).

## Subsequent Slice Plan

Each later phase adds one vertical slice on top of this skeleton without altering its architectural decisions:

- Phase 2 (M1): disposition (keep/skip) + content-addressed staging with write-path verification + cross-drive dedup
- Phase 3 (M2): two-tier (rules + local-only LLM) classification with auditability
- Phase 4 (M3): reviewed move-plan → verified archive materialized by atomic rename
- Phase 5 (M4): date-organized photo/video memories with companion pairing
- Phase 6 (M5): per-drive verification proofs + retirement certificates
- Phase 7 (M6): continuous crash-safe INGEST watcher + scheduled integrity sweeps + cross-OS CI
