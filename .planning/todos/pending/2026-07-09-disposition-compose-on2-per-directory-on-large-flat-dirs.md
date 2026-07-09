---
created: 2026-07-09T01:20:00.000Z
title: "compose_object_dispositions is O(files²) per directory — minutes of CPU on large flat dirs"
area: general
files:
  - src/diskarchiver/disposition/rules.py:332
  - src/diskarchiver/disposition/rules.py:357
  - src/diskarchiver/disposition/rules.py:137
---

## Problem

`disposition.rules.compose_object_dispositions` is near **O(D²) per directory**,
where D = files in that directory. In the per-sighting loop (rules.py:357):

```python
names = list(dir_files[(drv, parent)])          # rebuilds a D-element list PER file
sv = sighting_verdict(name, dir_rel, names, ...) # which iterates `names` again
```

`sighting_verdict` (rules.py:137) calls `classify_directory(dir_rel_path,
dir_file_names, ...)` — whose result depends only on the *directory* (dir_rel_path,
the filename set, in_backup, rulepack), NOT on the individual `name` — yet it is
recomputed for every one of the D files in the directory, each time over the full
D-element list. So a directory with D files costs ~D² work.

**Evidence (ADATA corpus, dry-run 260709-c73):** the disposition compose ran for
**13+ minutes at 99% CPU** on 65,380 objects. The corpus has directories with
**19,871** and **19,367** files (plus 15,338 / 9,378 / …). 19,871² ≈ 395M
operations for a single directory, times several big dirs ≈ >1B effective ops of
Python-level list-building + string matching. This is pure CPU over
already-hashed catalog rows (no I/O), so it is a code hotspot, not a disk limit.

This will bite the real campaign: any large flat directory — Downloads dumps,
camera photo folders, `node_modules`, PhotoRec `recup_dir.NN/` carve output —
triggers it. At ≤50 M raw files (scale envelope) this is a scaling hazard.

## Solution

Hoist the directory-level work out of the per-file loop:

1. **Memoize `classify_directory` per `(drv, parent)`** — compute the directory
   verdict ONCE per directory and reuse it for all D member files. This removes the
   dominant O(D²) term (→ O(D) per directory).
2. **Hoist `names = list(dir_files[...])`** out of the loop — build each
   directory's name list once, not per file.
3. Keep only the genuinely per-file part inside the loop (e.g.
   `junk.appledouble_verdict(name, names)` — verify it's O(1)/O(small), or
   precompute the AppleDouble pairing per directory too).

Add a perf regression guard: a fixture directory with a few thousand files should
compose in well under a second.

Discovered during quick task `260709-c73` (bounded Tier-2 dry-run). Related:
pre-scan survey todo (`2026-07-08-pre-scan-survey-to-flag-large-dirs-and-files-for-exclusion`)
flags large dirs for exclusion — but this is a code fix, independent of exclusion.
