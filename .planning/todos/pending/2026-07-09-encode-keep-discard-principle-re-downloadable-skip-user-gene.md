---
created: 2026-07-09T01:05:00.000Z
title: "Encode the keep/discard principle: re-downloadable → skip, user-generated → keep"
area: general
files:
  - src/diskarchiver/disposition/rules.py
  - src/diskarchiver/disposition/wordlists/
  - config/ (junk/os/application/sensitive rule packs)
  - src/diskarchiver/llm/schema.py (SKIP_REASONS vocabulary)
  - src/diskarchiver/llm/prompt.py (Tier-2 disposition prompt)
  - SPEC.md (disposition contract, FR-C9)
---

## Problem

The guiding disposition heuristic needs to be stated explicitly and encoded
consistently across the rule packs, the LLM skip-reason vocabulary, and SPEC, so
both the rule engine and the Tier-2 model apply the same criterion:

**If it can be obtained again, it may be discarded. If it is user-generated /
irreplaceable, keep it.**

- **Discardable (re-downloadable / regenerable):** operating systems, applications,
  installers, caches, and other regenerable bulk — e.g. Bitcoin/blockchain block
  data (re-syncable from the network), package caches, OS files. These have a
  canonical source elsewhere; losing the local copy loses nothing unique.
- **Keep (irreplaceable):** photos, videos, audio, text, documents — anything the
  user created or that has no re-downloadable source of truth.

This is exactly the axis the current `SKIP_REASONS` vocabulary gestures at
(`application, cache, empty, installer, junk, os`) but the *principle* behind it
("regenerable vs. irreplaceable") is not written down, and at least one important
case — **Bitcoin blocks / blockchain data** — has no clean skip_reason bucket
(it's not os/app/installer/cache/junk). Today `.bitcoin` is handled only by manual
`scan --exclude`, not by the disposition rules.

## Solution

Make the regenerable-vs-irreplaceable principle the stated backbone of disposition:

1. **SPEC (FR-C9 / disposition contract):** write the principle as the governing
   rule the skip vocabulary derives from — "re-obtainable ⇒ skip-eligible;
   user-generated/irreplaceable ⇒ keep."
2. **Skip-reason vocabulary (`llm/schema.py` `SKIP_REASONS`):** consider adding a
   `regenerable` (or `redownloadable`) reason to cover blockchain block data and
   similar large re-syncable payloads that don't fit os/app/installer/cache. Adding
   an enum value regenerates the GBNF + JSON schema automatically (single source),
   and bumps `prompt_version` — re-runs supersede cleanly.
3. **Rule packs / `disposition/rules.py`:** encode the obvious re-downloadable
   classes as rules (bitcoin/blockchain dirs, package caches, OS trees) so they get
   a confident rule skip rather than relying on the LLM or manual `--exclude`.
4. **Tier-2 disposition prompt (`llm/prompt.py`):** state the principle in the
   instruction block so the model's judgement on ambiguous trees follows the same
   criterion.

**Safety invariant unchanged (G1/NG4):** "may be discarded" means *proposed skip →
reviewed exclusion*, never auto-deletion. The principle sets the default lean; the
human still disposes, and low-confidence skips route to review. This is consistent
with the label-free gate direction (todo `2026-07-09-run-m2-pilot-as-label-free-gate`):
every skip enters a reviewed exclusion manifest before a drive retires.

Directly relevant to the in-flight dry-run (quick `260709-c73`): the disposition
rules being exercised right now are exactly where this principle lands.
