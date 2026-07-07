"""Shared Phase-2 (M1) integration-test corpora + destination fixtures.

This package holds the deterministic synthetic corpora every later
disposition / CAS / dedup / ingest plan and the two scale benchmarks consume,
so results are comparable across plans against one canonical corpus:

* :mod:`multi_drive` — a real on-disk multi-drive source tree with content
  duplicated across ≥3 drives (identical BLAKE3 hashes), junk/OS/app/backup
  trees, and a buried user directory (the G-11 case), plus the matching
  catalog ``files``/``objects`` rows.
* :mod:`scale` — a benchmark-gated N-row/M-object catalog generator with a
  controlled duplicate factor; the 10M/4M invocation is opt-in behind the
  ``benchmark`` pytest marker only.
* :mod:`sensitive_corpus` — a labelled, secret-free sensitive-material
  skeleton (public test vectors / magic-byte stubs / throwaway keys only).

Every generator writes strictly under a pytest tmp root; nothing outside the
tmp sandbox is ever created or modified (threat register T-02.3-01).
"""

from __future__ import annotations
