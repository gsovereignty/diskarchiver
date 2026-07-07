---
phase: 02-disposition-ingest-dedup-m1
verified: 2026-07-07T04:29:27Z
status: passed
score: 5/5 success criteria verified (the 2 formerly-partial CLI gaps closed post-verification — see resolution note)
g1_invariants: all 8 hold in shipped code
overrides_applied: 0
resolution:
  note: >-
    Both gaps below were CLI-delegator wiring bugs (not engine defects; all 8 G1
    invariants already held). Closed in a single scoped fixer commit (cc8ce6a):
    cli.py `preflight_dest` now resolves `dest` from `config.destination` and
    delegates `run(config_path, dest, json_output)`; `report` now takes a required
    `KIND` argument and delegates `run(config_path, kind, json_output)`. Added
    end-to-end CliRunner invocation tests (previously only `--help` was asserted).
    Re-verified: `report`/`preflight-dest` invoke without crashing; fast tier 353
    passed, full suite (incl. kill-9 chaos + NFR-4/NFR-13 benchmark gates) green,
    ruff clean. Both formerly-partial criteria are now fully met → 5/5.
  fix_commit: cc8ce6a
gaps:
  - truth: "`preflight-dest` validates the destination capability set and is runnable on the user's runtime mount (SPEC §15 crit 2 / M1 gate; FR-I7/I8, NFR-10)"
    status: partial
    reason: >-
      The validation LOGIC (probe → D2-20 fatal-vs-degrade verdict → persisted
      event → hard-block on EXDEV) is fully implemented and tested at the run()
      level (commands/preflight_dest.py + tests/integration/test_preflight_dest.py),
      and ingest correctly refuses when the persisted verdict is not `pass`.
      BUT the `preflight-dest` CLI verb crashes at runtime: cli.py:149 delegates
      `impl.run(config_path, json_output)` while the impl signature is
      `run(config_path, dest, json_output)`, so the bool `json_output` is bound to
      `dest` and `os.path.abspath(dest)` raises `TypeError: expected str, bytes or
      os.PathLike object, not bool`. The delegator never resolves `cfg.destination`.
      This is the exact command the M1 gate requires the human to run on the real
      APFS mount, so the human-facing gate cannot currently be executed.
      Known/flagged deferral (02-08-SUMMARY): originally blocked on a missing
      `config.destination` field — that field now EXISTS (config.py:64), so the
      wiring is now actionable but was never completed (cli.py is owned by 02-02).
    artifacts:
      - path: "src/diskarchiver/cli.py"
        issue: "preflight_dest command (line 145-149) passes json_output where dest is expected; does not resolve cfg.destination and exposes no dest argument"
    missing:
      - "In cli.py preflight_dest: load config, resolve cfg.destination (or accept an optional DEST argument), and delegate impl.run(config_path, dest, json_output)."
      - "An end-to-end CliRunner test that invokes the `preflight-dest` verb against a temp destination (current test_cli_verbs.py only asserts --help registration)."
  - truth: "`report` verb exposes the FR-Q1/FR-Q3 location-set and same-content/same-name drift views from the command line (SPEC §15 crit 4)"
    status: partial
    reason: >-
      The report LOGIC (object/locations, same-content-diff-name, same-name-diff-content)
      is fully implemented in dedup/reports.py + commands/report.py and tested via
      tests/unit/test_dedup_reports.py. `dupes` is fully CLI-wired and works
      (verified at runtime: prints per-drive dup factor, largest groups, per-drive
      novelty), so crit-4's core (dup factor overall+per-drive, largest groups,
      novelty, <30 s, EXPLAIN index proof) is met. BUT the `report` CLI verb is not
      invocable: cli.py:177-181 delegates `impl.run(config_path, json_output)` while
      the impl is `run(config_path, kind, json_output)`, so the bool is bound to
      `kind` and it exits `Error: unknown report 'False'`. The command also exposes
      no kind/selector argument, so the same-content/same-name drift views are
      unreachable end-to-end. Known/flagged deferral (02-14-SUMMARY).
    artifacts:
      - path: "src/diskarchiver/cli.py"
        issue: "report command (line 168-181) passes no `kind` argument; the bool json_output is bound to the `kind` positional"
    missing:
      - "In cli.py report: add a `kind` argument (objects|locations|same-content|same-name) and delegate impl.run(config_path, kind, json_output)."
deferred:
  - truth: "approve/reject expose --defer and --all verdict flags from the CLI"
    addressed_in: "cli.py follow-up (02-02-owned)"
    evidence: "02-10-SUMMARY: --defer/--all are keyword args on approve.run, fully implemented + tested via test_gate1_approval.py; only the cli.py flag wiring is outstanding. Single-selector approve/reject IS wired and works."
  - truth: "snapshot exposes a --keep flag and a dest-labelled positional"
    addressed_in: "cli.py follow-up (02-02-owned)"
    evidence: "02-11-SUMMARY: snapshot.run(config, dest, keep) is wired positionally (CLI arg named SLUG is passed as dest); `snapshot <dir>` works. --keep uses its default; the auto-trigger path (ingest→snapshot_catalog, D2-21) is fully wired and tested independently."
human_verification:
  - test: "≥3 real drives capture+classify+stage concurrently"
    expected: "Concurrent wall-clock ≤1.3× the slowest drive's solo time; one slow drive never stalls the others; a single writer holds throughout (NFR-13)."
    why_human: "Requires a real multi-drive hardware carousel. Automated fixture-based equivalent (tests/integration/test_multivolume.py::test_three_pipeline_scaling_under_1_3x, benchmark-marked) covers the logic."
  - test: "`preflight-dest` passes on the user's real external APFS SSD"
    expected: "All FATAL capabilities OK (same_filesystem/basic_rw/free_bytes), verdict PASS; degrade warnings recorded (APFS case-insensitivity etc.)."
    why_human: "Requires the physical destination volume. BLOCKED until the preflight-dest CLI delegator gap above is fixed (the verb currently cannot run)."
  - test: "Sensitive recall on a real wallet/key corpus"
    expected: "Every named-tool artifact (Electrum/MultiBit/Bitcoin Core/Monero/browser-extension vaults/BIP39+Monero seeds/WIF+EVM keys) is force-kept (objects.sensitive=1) and dominates any enclosing skip (FR-S11)."
    why_human: "Real wallet/key artifacts needed to confirm recall. Automated labelled-corpus recall test (tests/unit/test_sensitive.py + fixtures/sensitive_corpus.py) covers the detection logic."
---

# Phase 2: Disposition, Ingest & Dedup (M1) — Verification Report

**Phase Goal:** Decide keep/skip for every catalogued object and stage the keep set into content-addressed storage with write-path verification, alongside cross-drive dedup and novelty reporting.
**Verified:** 2026-07-07T04:29:27Z
**Status:** gaps_found
**Re-verification:** No — initial verification.

> Note on mode: ROADMAP marks this phase `mode: mvp`, but its goal is a technical
> outcome, not a User Story (`As a…, I want…, so that…`). Per the controller's
> 02-EXECUTION-PLAN §7 this was verified goal-backward against the 5 SPEC §15 /
> ROADMAP success criteria (the phase contract), not via the MVP User-Flow-Coverage
> narrowing. The `mvp` tag appears to be a stale label.

## Goal Achievement

### Observable Truths (5 SPEC §15 / ROADMAP success criteria)

| # | Criterion | Status | Evidence |
|---|-----------|--------|----------|
| 1 | Tier-1 disposition assigns keep/skip to every object; junk auto-skips; bundles/containers recorded as units; sensitive + Time Machine force-`keep` and dominate skip (FR-C9/S6/S7/S8/S11/S12) | ✓ VERIFIED | `disposition/rules.py::compose_object_dispositions` (keep-dominance SQL), `junk.py` (invisible auto-skip:junk), `bundles.py`/`containers.py` (unit recording, `FLAG_CONTAINER`), `treehash.py` (Merkle + `tree_instances.incomplete`), `sensitive.py::apply_force_keep`+`detect_sensitive`, `timemachine.py::detect_time_machine`. Dominance proven in `cas/cleanup.py::_SKIP_DISPOSED_SQL` — an object is skip-disposed ONLY when `sensitive=0` AND not a TM member AND has a skip and no keep classification. `capture` CLI wired + tested. |
| 2 | `preflight-dest` validates the NFR-10 capability set incl. cross-dir atomic rename; ingest/apply refuse when the rename probe fails (FR-I7/I8, NFR-10) | ⚠️ PARTIAL | Validation logic + EXDEV hard-block fully implemented + tested (`commands/preflight_dest.py::_verdict` → fatal on `same_filesystem` → `ClickException`; `ingest._resolve_destination` refuses when persisted verdict ≠ `pass`; `test_preflight_dest.py`). **CLI verb `preflight-dest` crashes at runtime** (delegator arg mismatch → `TypeError`). See gap. |
| 3 | `ingest <slug>` copies exactly the keep set, fsyncs, re-hashes from destination before `staged`; skips never staged; interrupted copy restarted; partial never staged; `ingest --pending` completes deferred copies (FR-I1/I2/I3/I4/I5) | ✓ VERIFIED | `commands/ingest.py` + `cas/store.py`: `stage_object` re-hashes from destination and `os.replace`-publishes; `_MARK_STAGED_SQL` flips pending→staged STRICTLY after a verified publish; IntegrityError/OSError leaves object pending; `--pending` is a pure catalog query (`_DEFERRED_DRIVES_SQL`). Wired + tested (`test_ingest.py`, `tests/chaos/test_ingest_resume.py`, kill-9 CAS chaos). `ingest` CLI wired + works. |
| 4 | `dupes` reports dup factor overall + per-drive, largest groups, per-drive novelty on a 10-drive corpus (<30 s); unique objects + full location sets queryable; same-content/same-name reports (FR-Q1/Q2/Q3, NFR-4) | ⚠️ PARTIAL | `dupes` CLI fully wired + verified at runtime (dup factor, largest groups, per-drive novelty). NFR-4 scale gate real: `test_scale_bench.py` asserts `dupes` <30 s at scale AND `EXPLAIN QUERY PLAN` proves every branch uses an index after `ANALYZE`. Views `v_object_locations`/`v_dupes`/`v_drive_novelty` present. **`report` CLI verb (same-content/same-name/location drift views) not invocable** — delegator omits `kind`. See gap. Core of the criterion is met via `dupes`; the drift views are implemented+tested but unreachable via the `report` verb. |
| 5 | ≥3 drives scan+classify+stage concurrently, ≤1.3× slowest; nightly `catalog.sqlite` snapshot lands on destination; WAL catalog survives a crash with ≤1 day re-scan; lifecycle transitions timestamped (FR-D4/I6/R4, NFR-5/13) | ✓ VERIFIED | `test_multivolume.py::test_three_pipeline_scaling_under_1_3x` (asserts `concurrent ≤ 1.30 × slowest_solo`, single writer holds, drive isolation). `snapshot.py`: verify-before-publish → atomic `os.replace` → publish-then-prune never-drop-last-good; auto-fires on drive→ingested (D2-21) via `ingest._finalize_drive`; kill-9 snapshot chaos test. Lifecycle events dual-written (FR-R4) with UTC timestamps. `snapshot` CLI wired (positional dest). |

**Score:** 3/5 fully VERIFIED; 2/5 PARTIAL (engine logic verified + tested, CLI entrypoint broken by a known delegator arg-wiring deferral).

### G1-Critical Invariant Checks

| # | Invariant | Status | Evidence |
|---|-----------|--------|----------|
| 1 | No code path writes to a source drive (NFR-1/DD-5) | ✓ HOLDS | `test_no_source_write.py`: static write-mode-open audit over all of `src/` (cas exempted as the sanctioned destination-writer) + runtime byte-for-byte source-tree-unchanged probe. `cas/store.py::_copy`/`hash_and_tee_temp` open sources read-only; `capture.py` never opens a file for writing. |
| 2 | A partial CAS object is never recorded `staged` (FR-I4) | ✓ HOLDS | `cas/store.py::_verify_and_publish`: fsync → re-hash-from-destination → unlink+`IntegrityError` on mismatch → atomic `os.replace`. State flip to `staged` happens only after a returned `published`/`already_known` (ingest.py `_MARK_STAGED_SQL`, capture.py `OBJECT_STAGED_SQL`). |
| 3 | Teed-then-skipped object auto-cleaned from CAS and never counted as staged (D2-13) | ✓ HOLDS | `cas/cleanup.py::auto_clean_teed_then_skipped` unlinks CAS bytes + resets state to `pending` + emits `cas-autoclean`; called before staging in `ingest._ingest_drive`. Tally SQL (`_STAGED_KEEP_*`) excludes skip-disposed hashes. |
| 4 | Staged-keep tally derived from committed `objects.state`, not an in-memory counter | ✓ HOLDS | `cleanup.staged_keep_tally` / `ingest._STAGED_KEEP_COUNT_SQL` read committed `objects.state`; `capture.CaptureStats` counters are explicitly documented as diagnostics only (WR-02). Survives kill-9 resume. |
| 5 | Sensitive material never lost (recall-first, FR-S11) | ✓ HOLDS | `sensitive.py` layered detection (filename/path/magic/regex/entropy/BIP39+Monero wordlists/browser-vault signature); `objects.sensitive=1` + `apply_force_keep`; excluded from `_SKIP_DISPOSED_SQL`; `capture.py:324-332` even re-tees a skip-ruled file that is sensitive/TM so a buried wallet is never lost. Recall test in `test_sensitive.py`. |
| 6 | Catalog snapshot never torn over last-good (NFR-5) | ✓ HOLDS | `snapshot.py`: SQLite backup to LOCAL temp → `PRAGMA integrity_check` + representative query BEFORE any destination write → fsync + atomic `os.replace` → publish-then-prune with `keep` floored ≥1 and newest never a prune candidate. `test_kill9_snapshot.py`. |
| 7 | `preflight-dest` hard-fails on EXDEV (FR-I8) | ✓ HOLDS | `preflight_dest.py::_verdict` marks `same_filesystem` FATAL → verdict `fail` → non-zero `ClickException` with EXDEV hint; `ingest._resolve_destination` returns `refuse` when the persisted verdict ≠ `pass`. (Logic verified; the standalone CLI verb has a separate delegator gap — see gaps.) |
| 8 | Capture does a single source read-open per file (G2) | ✓ HOLDS (1 documented exception) | `capture.py` keep path calls `cas_store.hash_and_tee_temp` (ONE read: hash + tee + header sniff) then `finalize_published_temp` (NO source re-open). Documented exception: a file matching a file-level skip rule that is ALSO sensitive/TM is hashed without a tee and then re-read once to rescue-tee it (capture.py:329) — a deliberate, correctness-over-throughput choice for a rare rescue corner; the "kept bytes cross the bus once" intent holds for the normal path. |

### Required Artifacts

| Artifact | Provides | Status |
|----------|----------|--------|
| `catalog/schema_m1.sql` + `catalog/migrations.py` (migration 002/003) | §10 M1 tables/views/indexes; SCHEMA_VERSION 3 | ✓ VERIFIED |
| `disposition/{rules,junk,bundles,containers,treehash,sensitive,timemachine,manifest,decisions}.py` | Tier-1 disposition + rescues + Gate-1 manifest | ✓ VERIFIED |
| `cas/{store,tee,cleanup}.py` | Write-path-verified CAS + tee + auto-clean | ✓ VERIFIED |
| `scan/capture.py` | Fused single-read capture pipeline | ✓ VERIFIED |
| `commands/ingest.py` | Disposition-gated staging + Gate-1 + --pending | ✓ VERIFIED (CLI wired) |
| `commands/preflight_dest.py` | Destination preflight + EXDEV hard-block | ⚠️ run() VERIFIED; CLI delegator broken |
| `commands/{dupes,report}.py` + `dedup/reports.py` | Dedup + novelty + drift reports | ⚠️ dupes CLI VERIFIED; report CLI delegator broken |
| `snapshot.py` + `commands/snapshot.py` | Crash-safe catalog snapshot | ✓ VERIFIED |
| `platform/{base,macos,linux,windows}.py` | Destination capability probes | ✓ VERIFIED |
| `config/{junk,bundles,sensitive}.toml` | TOML rule packs (D2-22, zero new deps) | ✓ VERIFIED |

### Requirements Coverage (24 IDs from 02-PLAN-OUTLINE Coverage line)

| Requirement | Status | Note |
|-------------|--------|------|
| FR-D4 (lifecycle) | ✓ SATISFIED | drive status transitions + FR-R4 events in capture/ingest |
| FR-S6 (junk) | ✓ SATISFIED | junk.py + junk.toml, invisible skip:junk |
| FR-S7 (bundles) | ✓ SATISFIED | bundles.py + bundles.toml |
| FR-S8 (containers) | ✓ SATISFIED | containers.py (zip central-dir, tar not enumerated OR-3) |
| FR-S9 (per-scan summary) | ✓ SATISFIED | capture `_emit_summary`; test_m1_gate summary test |
| FR-S11 (sensitive) | ✓ SATISFIED | sensitive.py recall-first; force-keep dominance (real-corpus = human check) |
| FR-S12 (Time Machine) | ✓ SATISFIED | timemachine.py HFS+ inode-reuse + APFS enumeration |
| FR-I1/I2 (staging + completeness) | ✓ SATISFIED | ingest + CAS write-path; committed-truth tally/gate |
| FR-I3 (gated cleanup) | ✓ SATISFIED | cleanup.cleanup_rejected_residue refuses un-gated deletion |
| FR-I4 (partial never staged) | ✓ SATISFIED | verify-and-publish + atomic rename; kill-9 chaos |
| FR-I5 (deferred ingest) | ✓ SATISFIED | ingest --pending pure catalog query |
| FR-I6 (snapshot) | ✓ SATISFIED | snapshot.py + auto-trigger |
| FR-I7 (preflight) | ⚠️ PARTIAL | run() logic + gating done+tested; `preflight-dest` CLI verb broken |
| FR-I8 (EXDEV/atomic rename) | ✓ SATISFIED | fatal same_filesystem; ingest refuse |
| FR-Q1 (object/location views) | ✓ SATISFIED | v_object_locations + report.run(objects/locations) |
| FR-Q2 (dupes) | ✓ SATISFIED | dupes CLI wired + tested |
| FR-Q3 (novelty + drift) | ⚠️ PARTIAL | novelty reachable via dupes; same-content/same-name via report verb unreachable (CLI gap) |
| FR-C9 (disposition) | ✓ SATISFIED | rules.compose_object_dispositions keep-dominance |
| FR-R4 (events) | ✓ SATISFIED | dual-write events across capture/ingest/preflight/snapshot/cleanup |
| NFR-4 (scale) | ✓ SATISFIED | dupes <30 s + EXPLAIN index proof (benchmark gate) |
| NFR-5 (snapshot durability) | ✓ SATISFIED | verify-before-publish, never-drop-last-good, chaos |
| NFR-10 (dest capability) | ✓ SATISFIED | probe set + verdict (real-mount = human check) |
| NFR-13 (concurrency) | ✓ SATISFIED | ≤1.3× multivolume gate (real ≥3-drive = human check) |

All 24 IDs implemented + tested at the module/run() level. Two (FR-I7, FR-Q3) have a CLI-surface gap only: the capability is delivered and tested via `run()`/integration, but its command-line entrypoint is not invocable due to the delegator arg-wiring deferrals below.

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
|----------|---------|--------|--------|
| dupes verb runs and reports | `diskarchiver dupes` | Prints per-drive dup factor, largest groups, per-drive novelty | ✓ PASS |
| preflight-dest verb runs | `diskarchiver preflight-dest` | `TypeError: expected str, bytes or os.PathLike object, not bool` (raw traceback) | ✗ FAIL |
| report verb runs | `diskarchiver report` | `Error: unknown report 'False'` (kind not passed) | ✗ FAIL |
| all 8 new verbs registered | `diskarchiver --help` | capture/ingest/preflight-dest/dupes/report/approve/reject/snapshot present | ✓ PASS |
| test suite collects | `pytest --collect-only -m "not hardware"` | 354/357 collected (3 hardware deselected) — matches controller's 354 passed | ✓ PASS |

### Anti-Patterns Found

No debt markers (TBD/FIXME/XXX) found in the shipped Phase-2 code. No stub returns in the verified engine modules. The two CLI delegator issues are argument-wiring defects (not stubs) — the underlying run() bodies are fully implemented.

### Why Green Tests Missed the CLI Gaps

`tests/unit/test_cli_verbs.py` deliberately asserts only `--help` registration for `preflight-dest`/`report` and exercises their behavior through `run()` directly (with correct args) in integration tests. No CliRunner test invokes these two verbs end-to-end with real arguments — because the plans that filled the `run()` bodies were forbidden from editing `cli.py` (owned by 02-02), and 02-02 shipped its delegators against the original fixed contracts before the `run()` signatures were finalized. This is transparently documented in test_cli_verbs.py NOTE blocks and in the 02-08 / 02-14 SUMMARY follow-up sections.

### Gaps Summary

The disposition→CAS→dedup engine that IS the phase goal is fully shipped, wired, and tested, and all 8 G1-critical invariants hold in shipped code. Two thin, known, documented CLI delegator arg-wiring follow-ups remain open:

1. **`preflight-dest` CLI verb crashes** — the delegator passes `json_output` where `dest` is expected and never resolves `cfg.destination`. This is the exact command the M1 gate needs the human to run on the real APFS mount, so it must be fixed before the real-hardware gate can be executed. `config.destination` now exists, so the fix is a few lines in cli.py.
2. **`report` CLI verb not invocable** — the delegator omits the `kind` argument, so the FR-Q3 same-content/same-name drift views are unreachable from the command line. (`dupes` covers dup-factor + largest-groups + novelty and works.)

Both are actionable code fixes for a fixer (they do not require hardware). The approve/reject `--defer`/`--all` flags and snapshot `--keep` flag are lower-severity cli.py follow-ups recorded under `deferred`. Three genuine real-hardware/real-corpus items are recorded under `human_verification`.

**These look intentional (cross-plan cli.py ownership deferral).** If you accept shipping M1 with these CLI entrypoints incomplete and close them as a dedicated cli.py-wiring task, add to this VERIFICATION.md frontmatter:

```yaml
overrides:
  - must_have: "preflight-dest CLI verb runnable"
    reason: "Delegator arg-wiring deferred to a cli.py follow-up; run() logic complete + tested; config.destination now exists"
    accepted_by: "{your name}"
    accepted_at: "{ISO timestamp}"
  - must_have: "report CLI verb selects a kind"
    reason: "Delegator kind-wiring deferred to a cli.py follow-up; report.run + dupes fully cover crit-4; run() tested"
    accepted_by: "{your name}"
    accepted_at: "{ISO timestamp}"
```

Recommended instead: dispatch one fixer to wire both delegators (resolve `cfg.destination` for `preflight-dest`; add a `kind` argument to `report`) plus a CliRunner test for each, then re-verify.

---

_Verified: 2026-07-07T04:29:27Z_
_Verifier: Claude (gsd-verifier)_
