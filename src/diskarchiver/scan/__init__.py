"""The read-only scan pipeline (SPEC §8.2 FR-S1/S2, §11.1).

A thin reader-walk -> blake3 hash -> single-writer pipeline for one drive. The
core here is pure-portable: it never calls an OS API beyond stdlib ``os.stat``
(birthtime, the one OS-specific read, is delegated to the Platform adapter,
DD-11) and never opens a source path for writing (NFR-1). Multi-drive
concurrency correctness comes from the single :class:`~diskarchiver.catalog.
writer.CatalogWriter`; resume/health/signals are added in later plans.
"""

from __future__ import annotations
