# Archive taxonomy v1 (FR-C1 — normative; embedded in Tier-2 prompts)

Primary split: **made-by-us vs collected**. Top level frozen at nine buckets; new needs
become second-level folders, never new roots. Research basis: Library of Congress personal
digital archiving guidance, r/datacurator filetree (vocabulary only), Johnny.Decimal
principles (small fixed top level, index file) — see SPEC.md §12.1.

```
archive/
  memories/
    photos/YYYY/YYYY-MM-DD[_event-slug]/
    videos/YYYY/YYYY-MM-DD[_event-slug]/
    audio/
    memorabilia/<person>/YYYY/
  documents/{finance,legal,medical,education,work,property,identity,personal}/
  correspondence/<person-or-account>/
  projects/<YYYY_name>/
  library/{music,ebooks,movies-tv,software,games}/
  sensitive/{wallets,keys,credentials,other}/      # FR-S11: always kept, always here
  backups/                                          # FR-C10: versioned sets, losslessly folded
    time-machine/<machine>/
      latest/…                             # newest snapshot as a full ordinary tree
      versions/<path>/<name>@<stamp>.<ext> # every superseded file version, exactly once
      snapshots/<stamp>.tsv                # per-snapshot manifest: path, hash, size, times
  date-uncertain/{photos,videos}/
  _meta/{README.md,manifests,catalog-exports,retirement-reports,taxonomy-history}/
```

## Inclusion rules (one line each — written for the LLM classifier)

- **memories** — created by or depicting the family, valued for sentiment. A birthday video
  belongs here; a downloaded film belongs in `library/movies-tv`.
- **documents** — records of legal, financial, medical, or practical affairs, regardless of
  format. A scanned lease PDF belongs here; a scanned love letter belongs in
  `correspondence`.
- **correspondence** — person-to-person communication in any medium: letters, cards,
  email exports (mbox/PST kept whole as containers).
- **projects** — original creative or technical work products (code, writing, design,
  composed music), kept whole per project: files inside a project tree stay with the
  project even if they'd individually classify elsewhere.
- **library** — third-party published content the family merely collected.
- **sensitive** — anything that looks like a wallet, private key, or credential (SPEC
  FR-S11) — always kept, always placed here regardless of what else it resembles; the user
  triages later. A sensitive flag overrides every other placement.
- **backups** — versioned backup sets whose history must survive intact, above all Time
  Machine trees (SPEC FR-C10): folded losslessly into `latest/` + superseded `versions/` +
  per-snapshot `snapshots/*.tsv` manifests. Ad-hoc "Backup of old PC/" folders are *not*
  here — they go through normal classification.
- **date-uncertain** — media with no trustworthy capture date (no EXIF, implausible clock,
  untrusted mtime); pending curation, organized by best-guess decade where possible.
- **_meta** — data *about* the archive, never family content. `README.md` is a
  plain-English map of this structure and ships with every backup copy.

## Design principles

1. Creator-vs-collector is the primary split — it tracks sentimental value and curation
   effort better than file format.
2. Date-first inside `memories` (ISO-8601, year then dated event folder); topic-first
   everywhere else.
3. Documents are per-topic, not per-person (estates and finances interleave people).
4. Ambiguity tiebreak: *which folder would a grandchild look in first?*
5. There is **no** unsorted destination bucket. The staging CAS is the only triage space;
   files only ever leave it, and it trends to zero (deleted per SPEC FR-I3/FR-V2).
6. Event slugs (`_event-slug`) are curation-time renames (SPEC FR-P6 migrations), not
   classifier output — the planner places by capture date alone.

## v1 finalization against real data (D3-12)

The nine **top-level buckets are frozen** (SPEC §12.1) and stay frozen; only the
second-level folders are in play for M2. This section records the D3-12 sanity-check
of those second-level folders against real catalogued data, run via
`classify --coverage`.

- **Status:** the real M1 catalog is **not yet populated** at freeze time, so the
  sanity-check was run against the deterministic `m1_catalog` fixture (which spans
  Tier-1 and Tier-2 kinds, cross-drive duplicates, a sensitive object and a
  Time-Machine tree). The ≥80% Tier-1-coverage confirmation against the *real*
  corpus is therefore **left open for end-of-phase human verification**
  (`human_verify_mode = end-of-phase`).
- **Second-level folders:** retained as the researched v0 set below — the fixture
  produced no evidence warranting an add/rename/merge, and D3-13 forbids inventing
  a second-level folder the data does not justify. When the real corpus is scanned,
  re-run `classify --coverage`, inspect the per-bucket volume + needs-review sample,
  and adjust the second level here (top level stays frozen).
- **D3-13 holds:** objects that fit no enumerated second-level folder are placed at
  the top-level bucket and flagged `needs_review` — never a silently-invented
  folder. The coverage harness reports these as the "poorly-fitting" sample.
- **`prompt_version` coupling:** this file is rendered **byte-identically** into the
  Tier-2 instruction block, so *any* edit here (including this note) bumps the
  `prompt_version` by design; existing Tier-2 classification rows would then be
  superseded on the next run. No Tier-2 rows exist yet, so nothing is superseded.
