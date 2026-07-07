"""Tier-1 placement + Tier-2 orchestration (Phase 3 / M2).

Mirrors the :mod:`diskarchiver.disposition` package: the deterministic Tier-1
placement engine (:mod:`.placement_rules`, FR-C2) and the read-only FR-Q4
path-provenance aggregation (:mod:`.provenance`) live here. Everything is pure /
catalog-only — no source reads, no OS calls — and every catalog write funnels
through the single :class:`~diskarchiver.catalog.writer.CatalogWriter`.
"""

from __future__ import annotations
