---
phase: 02-disposition-ingest-dedup-m1
plan: 02
subsystem: config + cli
tags: [config, rule-packs, toml, cli, interface-first, D2-22, FR-S6, FR-S7]
requires: []
provides:
  - "config.load_rule_pack (fail-closed, versioned rule-pack loader)"
  - "config/junk.toml + config/bundles.toml (TOML-native rule packs)"
  - "8 registered CLI verbs (capture, ingest, preflight-dest, dupes, report, approve, reject, snapshot) as lazy-delegator stubs"
affects:
  - "02-04 disposition engine (consumes load_rule_pack('junk'))"
  - "02-05 bundle/container detection (consumes load_rule_pack('bundles'))"
  - "02-08/02-10/02-11/02-12/02-13/02-14 (fill the verb stub run() bodies)"
tech-stack:
  added: []
  patterns:
    - "TOML-native rule packs loaded via stdlib tomllib (D2-22, zero new deps)"
    - "Fail-closed loader (RulePackError) — inverse of graceful platform degrade"
    - "Lazy `from .commands import X as impl` verb delegation (M0 cli.py idiom)"
key-files:
  created:
    - config/junk.toml
    - config/bundles.toml
    - src/diskarchiver/commands/capture.py
    - src/diskarchiver/commands/ingest.py
    - src/diskarchiver/commands/preflight_dest.py
    - src/diskarchiver/commands/dupes.py
    - src/diskarchiver/commands/report.py
    - src/diskarchiver/commands/approve.py
    - src/diskarchiver/commands/reject.py
    - src/diskarchiver/commands/snapshot.py
    - tests/unit/test_rule_packs.py
    - tests/unit/test_cli_verbs.py
  modified:
    - src/diskarchiver/config.py
    - src/diskarchiver/cli.py
  removed:
    - config/junk.yaml
    - config/bundles.yaml
decisions:
  - "Rule packs are TOML-native (D2-22); no PyYAML taken — resolves OQ-1 with zero new deps"
  - "Loader fails closed (T-02-01): malformed/missing pack raises RulePackError, never an empty set"
  - "content_hash is BLAKE3 hex of the raw shipped bytes; version defaults to 0 when absent"
metrics:
  duration: ~15m
  completed: 2026-07-07
  tasks: 3
  files: 14
status: complete
---

# Phase 2 Plan 02: Config Substrate + CLI Verb Surface Summary

Landed the Phase-2 config substrate and CLI verb surface: TOML-native `junk`/`bundles` rule packs, a fail-closed versioned `load_rule_pack` loader mirroring `config._overlay`, and 8 interface-first CLI verbs registered as lazy delegators — all with zero new dependencies (D2-22 honored, PyYAML explicitly not taken).

## What Shipped

**Task 1 — TOML rule packs (FR-S6/FR-S7, D2-22, resolves OQ-1)**
- `config/junk.toml` and `config/bundles.toml` are faithful TOML-native translations of the former YAML seeds, preserving every list entry and inline comment, including edge cases (`Icon\r` Finder custom-icon name, the `._*` AppleDouble `junk-if-sibling` rule). Each carries `version = 0`. `name_marker_bundles` is an array-of-tables.
- The superseded `config/junk.yaml` / `config/bundles.yaml` were removed (they were untracked, never committed, and no `src/` code loaded them — grep-confirmed 0 YAML references).

**Task 2 — Fail-closed rule-pack loader (T-02-01)**
- `config.py` gains `RulePackError`, a frozen `RulePack(name, version, content_hash, sections)` dataclass, and `load_rule_pack(name, *, config_dir=None, overlay_path=None)`.
- Reads raw bytes → BLAKE3 `content_hash` (deterministic) → `tomllib` parse → pops `version` (default 0) → remaining top-level keys become `sections`. Optional user overlay deep-merges via the existing `_overlay` helper (reused unchanged).
- Fail-closed: `FileNotFoundError` / `tomllib.TOMLDecodeError` / `OSError` are re-raised as `RulePackError`; the loader never returns an empty `sections` dict. This is the deliberate inverse of the graceful platform-degrade posture.
- `_DEFAULT_RULE_PACK_DIR` anchored at the repo `config/` dir (`parents[2]`), overridable for tests.

**Task 3 — 8 CLI verbs + interface-first stubs (§11)**
- Registered `capture`, `ingest`, `preflight-dest` (via `name="preflight-dest"`), `dupes`, `report`, `approve`, `reject`, `snapshot` in `cli.py` following the M0 `@main.command` + lazy-import idiom. `--json` on `preflight-dest`/`dupes`/`report`; `--pending` on `ingest`.
- 8 stub modules in `commands/` with the exact documented `run(config_path, ...) -> list[str]` signatures, each raising `click.ClickException("<verb> is not yet implemented (Phase 2)")` — no config/catalog access in the stub. Downstream plans (02-08..02-14) fill the bodies without touching `cli.py`.

## Key Files

- `/Users/gareth/git/diskarchiver/config/junk.toml`, `/Users/gareth/git/diskarchiver/config/bundles.toml`
- `/Users/gareth/git/diskarchiver/src/diskarchiver/config.py` (`load_rule_pack`, `RulePack`, `RulePackError`)
- `/Users/gareth/git/diskarchiver/src/diskarchiver/cli.py` (8 new verb registrations)
- `/Users/gareth/git/diskarchiver/src/diskarchiver/commands/{capture,ingest,preflight_dest,dupes,report,approve,reject,snapshot}.py`
- `/Users/gareth/git/diskarchiver/tests/unit/test_rule_packs.py`, `/Users/gareth/git/diskarchiver/tests/unit/test_cli_verbs.py`

## Commits

- `aa74143` feat(02-02): convert junk/bundles rule packs to TOML-native seeds
- `a684629` test(02-02): add failing tests for fail-closed rule-pack loader (TDD RED)
- `1f8c8e5` feat(02-02): add fail-closed versioned rule-pack loader to config.py (TDD GREEN)
- `2eada0a` feat(02-02): register 8 Phase-2 CLI verbs as lazy-delegator stubs

## Verification

- Primary gate (Task 1 one-liner): both packs parse via `tomllib`, spot-checked keys present, YAML seeds gone → `OK`.
- `tests/unit/test_rule_packs.py`: 8 passed (shipped load, version + content_hash, determinism, malformed → `RulePackError`, missing → `RulePackError`, overlay deep-merge).
- `tests/unit/test_cli_verbs.py`: 11 passed (help lists all 8 verbs + M0 verbs; each stub resolves and exits non-zero not-implemented).
- Full unit suite: **86 passed** (no M0 regression). `ruff check` clean on all touched files.
- `grep -rn -i yaml src/` → 0 hits (no YAML parser introduced).

## Deviations from Plan

### Auto-fixed / Noted

**1. [Note — verify one-liner imprecision, not a code change] Task 3 raw grep count yields 10, not 8**
- **Found during:** Task 3 verification.
- **Issue:** The plan's Task-3 verify one-liner (`... | grep -E "capture|ingest|..." | wc -l | grep -qx "8"`) counts 10 lines, not 8, because two **pre-existing M0** help lines incidentally contain verb words: the M0 group docstring ("…scan (read-only) and **report** on drives") and the M0 `register` docstring ("**capture** identity + a mandatory…").
- **Resolution:** No acceptance criterion was weakened. The substantive criterion — "all 8 verbs listed in `--help`" — is genuinely met, proven by an anchored count (`grep -cE '^  (capture|ingest|preflight-dest|dupes|report|approve|reject|snapshot) '` → 8) and by the passing `test_cli_verbs.py`. I deliberately did **not** edit the M0 docstrings to force the loose grep to `8`, since those docstrings are outside this task's scope and altering prose to game a heuristic would be gaming, not fixing.
- **Files modified:** none (verification-method observation only).

## Threat Surface

- T-02-01 (fail-closed loader): mitigated and asserted by `test_rule_packs.py` (`pytest.raises(RulePackError)` on malformed + missing packs).
- T-02-02 (deserialization RCE): structurally eliminated — stdlib `tomllib` only, no PyYAML.
- No new security-relevant surface beyond the plan's `<threat_model>`.

## Known Stubs

The 8 `commands/*.py` modules are **intentional interface-first stubs** (see plan Task 3): each raises `ClickException("<verb> is not yet implemented (Phase 2)")` by design. Bodies are filled by the named downstream plans — capture→02-12, ingest→02-13, preflight-dest→02-08, dupes/report→02-14, approve/reject→02-10, snapshot→02-11. These are the deliberate contract surface this Wave-1 plan establishes, not accidental placeholders.

## Self-Check: PASSED

- config/junk.toml, config/bundles.toml, config.py, cli.py, all 8 command stubs, and both test modules exist on disk.
- Commits aa74143, a684629, 1f8c8e5, 2eada0a exist in `git log`.
