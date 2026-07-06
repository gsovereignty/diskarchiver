# Phase 1: Walking Skeleton (M0) - Discussion Log

> **Audit trail only.** Do not use as input to planning, research, or execution agents.
> Decisions are captured in CONTEXT.md — this log preserves the alternatives considered.

**Date:** 2026-07-06
**Phase:** 1-Walking Skeleton (M0)
**Areas discussed:** CLI surface & attach flow, status output, Health-halt & waiver posture, Scan resume & config

---

## CLI surface & attach flow

**Q: Command surface structure**
| Option | Description | Selected |
|--------|-------------|----------|
| Flat top-level verbs | `register`/`attach`/`scan`/`status`; matches ROADMAP verbs, fewest keystrokes | ✓ |
| Noun-grouped subcommands | `drive register`/`scan run`; more scalable namespace, more verbose | |

**Q: Attach identity confirmation (FR-D3)**
| Option | Description | Selected |
|--------|-------------|----------|
| Interactive prompt, flag to bypass | Show proposed match + signals, confirm/correct/new; `--confirm <slug>` for scripting | ✓ |
| Interactive only | Always prompt, no bypass | |
| Flag-driven only | `--confirm`/`--new`, no prompt | |

**Q: Slug assignment (FR-D2)**
| Option | Description | Selected |
|--------|-------------|----------|
| Auto-suggest, user edits | Propose from label + media class, user accepts/overrides | ✓ |
| Fully manual | User supplies, tool validates uniqueness | |
| Auto only | Deterministic, no edit | |

**Q: Physical-label output (FR-D2)**
| Option | Description | Selected |
|--------|-------------|----------|
| Plain stdout suggestion | slug + short ID + "write this on the sticker" line | ✓ |
| Writable label file | Also emit a label file to `_meta/` | |

**Notes:** All recommended options chosen. Rich HTML certs deferred to M5 (FR-R3).

---

## status output

**Q: Default rendering**
| Option | Description | Selected |
|--------|-------------|----------|
| Plain table + `--json` | Aligned columns default, JSON flag; zero extra deps, greppable | ✓ |
| Rich TUI table | Colored/boxed; adds dep outside §7.2, worse for logs | |
| JSON-first | Machine-first; poor at-a-glance human use | |

**Q: Running-scan progress**
| Option | Description | Selected |
|--------|-------------|----------|
| Periodic summary lines | Per-drive stderr lines every N s; log-friendly, concurrent-safe | |
| Live progress bars | Redrawing per-drive bars | ✓ |
| Quiet; poll via status | Scan quiet, watch via `status` | |

**Q: M0 status views**
| Option | Description | Selected |
|--------|-------------|----------|
| Global + per-drive detail | `status` fleet + `status <slug>` detail | ✓ |
| Global dashboard only | Fleet table only | |

**Q: Health flag prominence (FR-D5/FR-R1)**
| Option | Description | Selected |
|--------|-------------|----------|
| Column + top banner on fault | Always-shown column + prominent banner on any suspect/failing | ✓ |
| Column only | Column, no banner | |

**Notes:** User chose **live progress bars** over the recommended periodic-lines. Reconciled in CONTEXT
D-06: bars when stdout is a TTY, automatic fallback to periodic per-drive summary lines when non-TTY
(piped/redirected/unattended, NFR-9) so concurrent-drive scans and logs stay readable. User asked to be
flagged if they'd rather bars always — noted, currently the non-TTY fallback stands.

---

## Health-halt & waiver posture

**Q: M0 monitor completeness (B1/Q-1)**
| Option | Description | Selected |
|--------|-------------|----------|
| Full two-profile now | `default` + `optical` researched thresholds baked, validated on real drives this phase | ✓ |
| Read-error monitor only | Optical + SMART correlation deferred | |

**Q: `--accept-risk` behavior**
| Option | Description | Selected |
|--------|-------------|----------|
| Session-scoped, recorded | Relaxes for that session only, event-logged, re-arms next attach | ✓ |
| Permanent per-drive | Sticks to drive record | |

**Q: SMART unavailable (B4/Q-23)**
| Option | Description | Selected |
|--------|-------------|----------|
| Warn + continue, record `unavailable` | Never "healthy"; read-error monitor primary | ✓ |
| Block until acknowledged | Explicit ack flag required | |

**Q: Fault halt scope (NFR-13)**
| Option | Description | Selected |
|--------|-------------|----------|
| Only the faulting drive | Halt one pipeline, others continue | ✓ |
| Halt all pipelines | Global pause on any fault | |

**Notes:** All recommended options chosen; aligns with B1/Q-1, B4/Q-23, G-13, NFR-13.

---

## Scan resume & config

**Q: Resume mechanics (FR-S3/NFR-2)** — *user paused the batch to ask for a suggestion; discussed in detail then locked*
| Option | Description | Selected |
|--------|-------------|----------|
| Row-presence, upsert by (drive,relpath,scan_gen) | Catalog-as-checkpoint, re-walk + skip hashed rows, idempotent upsert; no cursor artifact | ✓ |
| Separate progress cursor | Persisted walk cursor; faster resume but can desync from catalog | |

**Q: Re-scan of an already-scanned drive**
| Option | Description | Selected |
|--------|-------------|----------|
| Idempotent same-generation resume | Recommended option; included a silent "no-op if done" | |
| Always new generation | Every invocation opens a fresh generation | ✓ (then reconciled) |

**Q: Reconciliation with NFR-2**
| Option | Description | Selected |
|--------|-------------|----------|
| Auto-resume incomplete, new gen otherwise | Transparent crash-resume (no re-read); new generation + full read only when no incomplete scan exists | ✓ |
| New generation always, even on resume | Re-reads from scratch every time — violates NFR-2 | |
| Let me restate | — | |

**Q: M0 TOML config knobs (NFR-8)**
| Option | Description | Selected |
|--------|-------------|----------|
| Paths + health + pipeline, defaults baked | Expose catalog path, health profiles, pipeline params; runs with no config file | ✓ |
| Minimal (paths only) | Thresholds/pipeline hardcoded | |

**Q: Config location**
| Option | Description | Selected |
|--------|-------------|----------|
| `--config` flag, default `./diskarchiver.toml` | Working-dir config, flag override | ✓ |
| XDG user config | Fixed `~/.config/diskarchiver/config.toml` | |

**Notes:** User initially chose "Always new generation," which conflicts with NFR-2 (kill -9 resume must not
re-read/duplicate work). Surfaced the conflict rather than encoding it silently; user confirmed the
reconciliation (D-14): automatic transparent resume of an *incomplete* scan (same generation, no re-read) vs
a new generation + full read when no incomplete scan record exists. No `--rescan` flag; branch is purely on
presence of an incomplete scan record. Resume mechanics (D-13) were locked after a detailed explanation of
re-walk-vs-cursor and the `UNIQUE(drive_id, relpath, scan_gen)` idempotent-upsert guarantee.

---

## Claude's Discretion

- Exact M0 catalog schema (subset of SPEC §10) — follow §10, add `scan_gen` + the uniqueness constraint.
- Content-signal extraction batching in M0 (FR-S5: `puremagic` MIME, exiftool EXIF/QuickTime, text-encoding).
- Per-OS read-only mount enforcement (NFR-1/DD-5); code-level no-write guarantee primary (B4/Q-22).

## Deferred Ideas

- NFR-9 unattended sleep-inhibit + completion notify (M0 optional/stretch).
- HTML reports / retirement certificates → Phase 6 (M5).
- Nightly catalog snapshot (FR-I6) + Backup-API mechanism (B6/Q-31) → Phase 2 (M1).
- Disposition / CAS / dedup → Phase 2 (M1).
- Full Linux/Windows adapter parity + cross-OS CI → Phase 7 (M6).
