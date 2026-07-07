---
phase: 02-disposition-ingest-dedup-m1
plan: 6
subsystem: disposition
tags: [sensitive, fr-s11, bip39, monero, entropy, magic-bytes, regex, redaction, python]

# Dependency graph
requires:
  - phase: 02-01
    provides: files.flags bitfield column (objects.sensitive persisted here downstream) + migration 002 applied
  - phase: 02-02
    provides: config.load_rule_pack TOML loader (versioned, content-hashed, fail-closed)
provides:
  - "detect_sensitive: layered recall-first FR-S11 detector (filename → path → magic → gated content-sniff[regex → extension-id vault → entropy → BIP39 → Monero]) returning a secret-free SensitiveHit"
  - "apply_force_keep(flags)|=FLAG_SENSITIVE + OBJECTS_SENSITIVE=1: the D2-04 absolute keep-override contract for 02-12/02-13 to persist and 02-04 keep-dominance to honor"
  - "Embedded BIP-0039 (2048) + Monero (1626) English wordlists + bip39_checksum_valid (stdlib hashlib, canonical zero-entropy vector)"
  - "config/sensitive.toml: versioned layered rule pack covering every D2-09 named tool"
affects: [02-04, 02-12, 02-13]

# Tech tracking
tech-stack:
  added: []
  patterns:
    - "Pure detector (scan/signals.py shape): config injected, catalog data for filename/path/magic (no re-read), bounded single-touch read-only sniff for content layers"
    - "Recall-first over-flag (D2-06): broad patterns, loose entropy floors; a false positive costs one kept file, a false negative loses a wallet (G1)"
    - "Secret-never-crosses-outward: SensitiveHit carries only rule_id/layer/confidence; logger emits rule_id+path only (ASVS V7, T-02.6-02)"
    - "Per-layer graceful degrade (ExifBatch philosophy): missing wordlist / unreadable file / malformed regex → None, never raises, never aborts the pass"
    - "Vendored public-domain wordlists as data modules (A4): no pip dep, exact-count assertion fails loud on corruption"

key-files:
  created:
    - src/diskarchiver/disposition/sensitive.py
    - src/diskarchiver/disposition/wordlists/__init__.py
    - src/diskarchiver/disposition/wordlists/bip39_english.py
    - src/diskarchiver/disposition/wordlists/monero_english.py
    - config/sensitive.toml
    - tests/unit/test_sensitive.py
  modified: []

key-decisions:
  - "config nests everything under [sensitive] (per plan), so consumers read RulePack.sections['sensitive']; detect_sensitive takes that sub-dict as `config`"
  - "BIP39 wordlist vendored verbatim from the canonical bitcoin/bips english.txt (2048, abandon…zoo, zero-entropy vector validates); Monero from monerobase src/mnemonics/english.h (1626)"
  - "checksum: CS = total_bits//33, entropy = total-CS; SHA-256 leading bits compared — accepts 12/15/18/21/24, False on non-list word or bad length, never raises"
  - "content-sniff reads max_sniff_bytes from offset 0 in ONE read-only open (reusing M0 header only if it already covers the ceiling); size + type gate enforced BEFORE any open"
  - "path/extension-id wallet dirs are caught by the path-glob layer (recall); the extension-vault content layer is an additional confirmation, not the sole path"
  - "entropy layer flags high-entropy hex/base64 tokens (loose floors) + a whole-file 'encrypted-container' heuristic (bits/byte ≥7.9, size%512==0, no known magic)"

requirements-completed: [FR-S11]

# Metrics
duration: ~30min
completed: 2026-07-07
---

# Phase 2 Plan 6: Sensitive-Material Detector (FR-S11) Summary

**A layered, recall-first Tier-1 detector that flags every cryptocurrency wallet, seed phrase, private key, and credential file so it can NEVER be silently skipped and lost at drive retirement (G1): filename/path/magic-byte layers over M0 catalog data plus a bounded, read-only, single-touch content-sniff running regex (PEM/OPENSSH/PGP/Ethereum-keystore/WIF/EVM-hex), browser-extension vault-signature, Shannon-entropy, and checksum-validated BIP39 (2048) / Monero (1626) mnemonic sub-layers — returning a secret-free `SensitiveHit` and a `apply_force_keep` override, with secrets provably absent from logs/hits and the sniff provably bounded.**

## What shipped

- **`disposition/sensitive.py`** (373 lines) — `detect_sensitive(path, *, filename, mime, header_bytes, size, config, opener=open)` short-circuits in recall order: `filename → path → magic → _content_layers`. The content layers are gated by the `[sensitive.sniff_types]` type allow-list AND the `max_sniff_file_size` ceiling *before* any `open`, then read at most `max_sniff_bytes` read-only in a single touch (G2). Exposes `SensitiveHit` (frozen, secret-free), `apply_force_keep`, `OBJECTS_SENSITIVE`, and imports `FLAG_SENSITIVE` from `scan/walk.py` (does not redefine the bit).
- **`disposition/wordlists/`** — vendored canonical BIP-0039 (2048) and Monero (1626) English wordlists as data modules; `load_bip39`/`load_monero` assert exact counts; `bip39_checksum_valid` reconstructs entropy and compares SHA-256 checksum bits (stdlib only).
- **`config/sensitive.toml`** (v0) — layered rule pack: bounded-sniff ceilings, type gate, filenames/paths, magic (Berkeley DB native+byte-swapped, KDBX, JKS), regex (PEM/OPENSSH/PGP/eth-keystore/WIF/EVM-hex), the three browser-extension ids + `{data,iv,salt}` vault signature, entropy floors, and mnemonic run lengths.
- **`tests/unit/test_sensitive.py`** (543 lines, 30 tests) — Task-1 wordlist/checksum/config, Task-2 per-layer + magic + sniff + degrade, Task-3 27-case labelled-corpus 100%-recall gate + secret-redaction gate + byte-ceiling gate.

## G1 invariants proven

- **100% recall** over every D2-09 named tool — the corpus is iterated and any miss fails the suite with the missing labels.
- **Redaction** — a unique sentinel embedded in a PEM body and a full BIP39 seed appear in NO log record, NO `SensitiveHit` repr, and NO exception; only `rule_id=`/`path` are logged.
- **Bounded sniff** — bytes read ≤ `max_sniff_bytes`, source opened ≤ 1 time in `"rb"` mode, and files over `max_sniff_file_size` skip the content-sniff (opener never called).
- **Renamed wallet** — a `wallet.dat` renamed to a random name is still caught by the Berkeley DB magic layer.

## Deviations from Plan

- **[Rule 3 - Blocking] config section nesting.** The plan specified `[sensitive]` + `[sensitive.*]` tables. TOML nests those under a single top-level `sensitive` key, so `config.load_rule_pack("sensitive").sections["sensitive"]` is the config dict, and `detect_sensitive` receives that sub-dict as `config`. Documented as a decision; no behavior change, no acceptance weakened.
- **Wordlist provenance (not a deviation, noted for audit):** network was sandboxed, so the canonical lists were sourced from verified local copies — BIP39 from the bitcoin/bips-equivalent `english.txt` (validated: 2048 words, `abandon`…`zoo`, zero-entropy vector checksum-valid) and Monero from `monerobase/src/mnemonics/english.h` (validated: exactly 1626 words, all lowercase-alpha). Both are public-domain reference data, not secrets.

No architectural (Rule 4) changes. No new dependencies (T-02.6-SC honored). No auth gates.

## Known Stubs

None. The detection contract is fully implemented; the downstream DB persistence of `objects.sensitive=1` + `files.flags|=FLAG_SENSITIVE` is intentionally out of scope (owned by 02-12 `capture` / 02-13 `ingest` through the single `CatalogWriter`, per the plan's scope boundary), and the keep-dominance SQL is owned by 02-04.

## Verification

- `uv run pytest tests/unit/test_sensitive.py -q` → 30 passed.
- `uv run pytest tests/unit -q` → 180 passed (no regressions).
- `uv run ruff check src/diskarchiver/disposition/ tests/unit/test_sensitive.py` → clean.

## Commits

- `b79e42e` feat(02-06): embed BIP39/Monero wordlists + author sensitive.toml rule pack
- `13dcb27` feat(02-06): layered recall-first sensitive detector with bounded redacted sniff
- `41d5ea9` test(02-06): labelled-corpus recall + redaction + byte-ceiling G1 gates

## Self-Check: PASSED
