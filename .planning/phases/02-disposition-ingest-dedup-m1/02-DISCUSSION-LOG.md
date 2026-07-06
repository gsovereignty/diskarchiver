# Phase 2: Disposition, Ingest & Dedup (M1) - Discussion Log

> **Audit trail only.** Do not use as input to planning, research, or execution agents.
> Decisions are captured in CONTEXT.md — this log preserves the alternatives considered.

**Date:** 2026-07-07
**Phase:** 2-Disposition, Ingest & Dedup (M1)
**Areas discussed:** Sensitive detection, Ingest strategy, Destination & preflight, Disposition & skip review

---

## Sensitive detection

| Option | Description | Selected |
|--------|-------------|----------|
| Recall-first (over-flag) | Any plausible match flags sensitive; FP trivial, FN catastrophic | ✓ |
| Balanced | Tighter patterns, accept small FN risk | |

| Option | Description | Selected |
|--------|-------------|----------|
| Disposition pass, content-sniff while attached | Catalog signals + source sniff during single touch | ✓ |
| Fold content-sniff into scan | Requires re-scanning M0 drives | |
| Filename/path/magic only in M1 | No content sniff; weakest recall | |

| Option | Description | Selected |
|--------|-------------|----------|
| Tier-1 patterns only in M1 | Defer LLM confirmation to M2 | ✓ |
| Pull minimal LLM confirmation into M1 | Enlarges M1, pulls OR-6 forward | |

| Option | Description | Selected |
|--------|-------------|----------|
| I draft it, you review | Draft sensitive.yaml from SPEC seed | |
| I draft it + you name specifics | Same + user names their tools | ✓ |

| Option | Description | Selected |
|--------|-------------|----------|
| Gated by type + size ceiling | Bound sniff cost | |
| Sniff all non-media under ceiling | Broader net | |
| You decide the bound | Discretion | ✓ |

**User's choice:** Recall-first; detection in disposition pass with content-sniff while attached;
Tier-1 only in M1; user drafts help + names specific tools; sniff bound → Claude's discretion.
**Notes:** User-named tools for guaranteed coverage: Electrum, MultiBit, Bitcoin Core/Qt (wallet.dat),
MetaMask, Rabby, Trust Wallet, Monero CLI, plaintext seeds, plaintext private keys. Captured with
detection subtleties (browser-extension vaults by extension-id + JSON signature; Monero 25-word
mnemonic; WIF/EVM hex keys) in CONTEXT.md D2-09.

---

## Ingest strategy

| Option | Description | Selected |
|--------|-------------|----------|
| Separate ingest first, fused as follow-on | De-risk; fusion is throughput | |
| Fused from the start | Scan-coupled fused pass primary | ✓ |
| Defer fused entirely past M1 | 2× read I/O all campaign | |

| Option | Description | Selected |
|--------|-------------|----------|
| Destination usually mounted during scans | Fusion is the norm | ✓ |
| Often scan without destination | Separate ingest workhorse | |
| Unsure yet | Opportunistic fusion | |

| Option | Description | Selected |
|--------|-------------|----------|
| scan auto-tees when destination present | Overloads scan | |
| Fusion behind a flag | Predictable but flag to forget | |
| Separate combined verb | Distinct verb, scan untouched | ✓ |

| Option | Description | Selected |
|--------|-------------|----------|
| Conservative — unoverturnable keeps only | Near-zero wasted writes | |
| Broad — anything not matching a skip rule | Max single-read coverage | ✓ |
| You decide | Discretion | |

| Option | Description | Selected |
|--------|-------------|----------|
| Approval gates apply/retire, not CAS writes | Preserves broad teeing | ✓ |
| Strict: no copy before approval | Neuters broad teeing | |

| Option | Description | Selected |
|--------|-------------|----------|
| capture | scan+hash+catalog+stage in one read | ✓ |
| scan-stage | Hyphenated descriptive | |
| intake | "take drive in" | |
| You decide | Discretion | |

**User's choice:** Fused from the start via a new `capture` verb (scan stays pure); destination
usually mounted; broad teeing; approval gates apply/retire not CAS writes.
**Notes:** Consequence locked — teed-then-skipped objects auto-cleaned from CAS (new cleanup case
beyond FR-I3). Separate ingest still required for ambiguous-keep / deferred / M0-scanned drives.

---

## Destination & preflight

| Option | Description | Selected |
|--------|-------------|----------|
| Single large external SSD/HDD, APFS | macOS-native, one FS, atomic rename trivial | ✓ |
| External drive, exFAT | Cross-OS but many capabilities degrade | |
| NAS / network volume | Highest preflight risk | |
| Not decided yet | Generic probe-and-report | |

| Option | Description | Selected |
|--------|-------------|----------|
| Fatal set blocks; rest warn-and-degrade | Matches DD-9/NFR-10 | ✓ |
| Strict — any miss blocks | Rules out degradable mounts | |

| Option | Description | Selected |
|--------|-------------|----------|
| Nightly timer + on drive-completion | Belt-and-suspenders | |
| Nightly timer only | Meets ≤1-day gate | |
| On drive-completion + manual | Event-driven | ✓ |

**User's choice:** APFS single external volume; preflight hard-blocks only the fatal set; catalog
snapshot on drive-completion + manual `snapshot`.
**Notes:** APFS default case-insensitivity flagged (matters at M3 collision handling, recorded by
preflight in M1). Snapshot mechanism → Claude's discretion (Q-31).

---

## Disposition & skip review

| Option | Description | Selected |
|--------|-------------|----------|
| Tier-1 rules only; ambiguous → keep | Matches milestone boundary | ✓ |
| Pull some Tier-2 disposition into M1 | Enlarges M1 | |

**Skip-manifest UX** — initial category-based rendering options (impact-sorted table / reason tree /
summary bars) were presented but **redirected by the user** toward a directory-first model.

| Option | Description | Selected |
|--------|-------------|----------|
| Auto-filter junk files invisibly | junk.yaml patterns dropped silently, not reviewed | ✓ |
| Retain everything in a retained folder | Strict directory-granularity, junk rides along | |

**User's choice / redirects:**
1. *"There could be a large number of files in the skip manifest. How can we show these in a way
   that's easy to parse?"* → confirmed the §8.6.1 decision-group collapsing (never list files).
2. *"The user is going to need to see a complete manifest of the directories involved, this is more
   important than category most of the time."* → reoriented the manifest to a **directory tree**,
   reason as annotation.
3. *"Let's make it simple: entire directories are either retained or skipped. We don't need to
   enable this for individual files."* → **directory-granularity disposition** (D2-01), the decisive
   simplification.
4. Junk files inside retained directories → auto-filter invisibly.

**Notes:** Two mandatory file-level rescue exceptions (sensitive + Time Machine) preserved as the
only file-level behaviors, alongside invisible junk auto-filtering. Object disposition derives from
directory decisions via keep-dominance (D2-02). Manifest = collapsible directory tree, complete list
written to file, approve/skip/defer per node with child-overrides-parent (D2-16/17/18).

---

## Claude's Discretion

- Sensitive content-sniff type gate + size ceiling (tunable config).
- Catalog snapshot mechanism (SQLite Online Backup API vs VACUUM INTO) — Q-31.
- `dupes`/`report` presentation (terminal table + `--json` default; HTML stretch).
- Bulk-approval affordances / confidence bands for the directory-tree manifest.
- Fused-pass eligibility mechanics, bounded write pool, per-drive concurrency (§11.1).
- Exact M1 schema additions (tree_instances/objects/classifications/exclusions + dedup/v_unaccounted
  views), extending per R-OQ2.

## Deferred Ideas

- `dupes`/`report` presentation format — user took the default; content SPEC-locked.
- Tier-2 LLM disposition, LLM sensitive-confirmation, placement/taxonomy — Phase 3 (M2).
- plan/review/apply, HTML review packs, collision resolution, metadata restoration, Time Machine
  folding materialization — Phase 4 (M3).
- Thumbnail sidecars, vision classification, catalog subset export — M2/later optional.
