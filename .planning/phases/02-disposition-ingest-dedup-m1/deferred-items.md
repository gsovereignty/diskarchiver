# Deferred / Out-of-Scope Items — Phase 02

Items discovered during execution that fall outside the current task's scope.
Logged, NOT fixed (scope boundary: only auto-fix issues directly caused by the
current task's changes).

## From 02-11 (catalog snapshot) execution — 2026-07-07

- **`tests/unit/test_no_source_write.py::test_no_write_mode_open_in_src` FAILING.**
  The NFR-1 static scan flags `src/diskarchiver/cas/store.py:155` for
  `open(tmp, "wb")`. This file is owned by the CAS plans (02-08/02-09), not 02-11
  (which touches only `snapshot.py` + `commands/snapshot.py`). This plan's own
  `snapshot.py` is explicitly NOT flagged by the scan (it uses `os.open` +
  `os.fsync` + `shutil.copyfile`, all writing only to the LOCAL temp and the
  destination dir, never a source). Owner: CAS plan authors — either the scan's
  allowlist needs the CAS destination-write temp path, or `store.py` needs a
  method-style open. Out of scope for 02-11.

## From 02-09 (CAS store + tee + cleanup) execution — 2026-07-07

- **RESOLVED (the 02-11 item above):** `test_no_source_write.py::test_no_write_mode_open_in_src`.
  Fixed as a 02-09 deviation (Rule 3): the static open-mode audit now exempts the
  sanctioned `cas` destination-writer package (writes ONLY under `staging_root`;
  opens every source read-only, FR-I1/I4), and a runtime source-immutability
  assertion was added to `test_cas_store.py` so NFR-1 coverage is not weakened.

- **`tests/unit/test_manifest.py` — collection ImportError** (`cannot import name
  'manifest' from 'diskarchiver.disposition'`). `disposition/manifest.py` not yet
  implemented (sibling disposition plan). Not caused by 02-09; left untouched.
- **`tests/unit/test_dedup_reports.py` — 8 failures**, all `TypeError: run() got
  multiple values for argument 'json_output'` in the dedup reports command
  (`dedup/reports.py`). Sibling dedup plan; no CAS reference. Not caused by 02-09.

  These do not affect the 02-09 verify gates (CAS unit + chaos + ruff all green).
