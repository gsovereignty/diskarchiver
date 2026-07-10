---
created: 2026-07-10T01:53:53.430Z
title: "Fix Tier-1 placement kind-vocabulary mismatch (0% coverage blocks M2 gate)"
area: classification
files:
  - src/diskarchiver/classify/placement_rules.py:94-137
  - config/categories.toml:57
  - src/diskarchiver/scan/ (files.kind producer — the coarse MIME-family detector)
---

## Problem

Tier-1 **placement** places **0 objects** on the live ADATA corpus (65,380 objects),
so FR-C2 coverage reads **0.0%** — far below the ≥80% M2 bar — and the NFR-7 wall-clock
projection is computed over the *entire* corpus as the Tier-2 remainder (≈661 h vs the
336 h ceiling, ~2× over). This is the top blocker between Phase 3 and a passing label-free
M2 gate, and it is **upstream of the LLM** (not a model or rule-quality problem).

**Root cause — kind-vocabulary mismatch.** `placement_rules.py::_kind_destination` resolves
each object's recorded `files.kind` via `config/categories.toml [tier1_category_map]` with a
plain `tier1_map.get(kind)`. The two vocabularies do not intersect:

- **Recorded `files.kind`** (coarse MIME families from the scanner):
  `image` (60,953), `NULL` (19,436 rows), `document` (5,238), `text` (1,418),
  `other` (822), `audio` (801), `video` (559), `archive` (199).
- **`tier1_category_map` keys** (fine-grained / composite rule-pack kinds):
  `image_raster+exif_camera`, `image_raw`, `video+camera_metadata`,
  `video+commercial_signals`, `audio+music_tags`, `email`, `docs_*`,
  `archives|disk_images`, `executables_installers`, `fonts`.

So: `image` ≠ `image_raster`/`image_raw`; bare `audio`/`video` ≠ the composite
`audio+music_tags`/`video+camera_metadata`; `document`/`text` lack the `docs_` prefix the
code's `_DOC_FAMILY_PREFIX` branch requires; and `archive` (singular) ≠ the `archives`
the code checks. Every object → `None` → the Tier-2 remainder.

**Compounding: sparse EXIF.** `exif` is populated on only **1,418 / 89,426** file rows, so
even after aligning the vocabulary the EXIF-gated `memories/photos|videos` and
`library/music` rules cannot fire for the ~61k images without a metadata-extraction pass
first — they would stay in the Tier-2 remainder regardless.

Verified 2026-07-10 by reading `placement_rules.py`, `config/categories.toml`, and querying
`catalog_adata.sqlite` directly (kind distribution + EXIF count). The dry-run (quick
`260709-c73`) ran Tier-1 *selection* + Tier-2 placement-on-300 but never surfaced this
because Tier-1 *placement* was never invoked until the 2026-07-10 re-gate.

## Solution

Decide how to reconcile the vocabulary (a SPEC/config + scan-stage change — out of scope
for a gate run):

1. **Preferred (rule-pack design intent): make the scan/selection stage record the
   fine-grained kinds** the rule pack expects — `image_raster`/`image_raw` (magic + EXIF),
   `docs_office`/`docs_text_pdf_ebook`, `audio+music_tags`, `video+camera_metadata`, etc.
   This is what `tier1_category_map` and `_kind_destination` were authored against.
2. **Cheaper fallback: add coarse bare-kind entries** to `tier1_category_map`
   (`image`, `document`, `audio`, `video`, `archive`, `text`) for coarser routing —
   lower fidelity, but immediately non-zero coverage. (Note `docs_*` and
   `archives|disk_images` are intentionally mapped to `""` = route-to-Tier-2.)
3. **Add a metadata/EXIF-extraction pass** (exiftool) so camera-EXIF photos, tagged music,
   and camera-metadata video route via the EXIF-gated rules rather than falling to Tier-2.

Whichever path: re-run `classify adata --tier1` and re-gate. Fixing this directly shrinks
the NFR-7 Tier-2 remainder (the biggest throughput lever — far more than model choice) and
lifts coverage toward the ≥80% bar. Ties to the label-free gate (quick `260709-n2p`) and
the "coverage is Tier-1-only" todo (add Tier-2 placement metrics).
