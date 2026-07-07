"""Tier-1 disposition engine (M1, FR-C9 / FR-S6).

The deterministic, directory-granularity keep/skip decision layer that runs
after indexing. Pure / catalog-only: no OS calls, no source reads.

  * :mod:`diskarchiver.disposition.junk` — FR-S6 junk-pattern matcher + the
    G-11 backup-tree gate.
  * :mod:`diskarchiver.disposition.rules` — the FR-C9 skip-reason vocabulary,
    the directory-granularity verdict classifier, and the keep-dominance
    object-verdict composition (with the sensitive / Time Machine overrides).
  * :mod:`diskarchiver.disposition.timemachine` — FR-S12 Time Machine detection:
    records each backup tree as a protected ``tree_instances`` row and exposes the
    ``is_protected_tree_member`` force-keep predicate (FR-C10/D2-04).
"""

from __future__ import annotations
