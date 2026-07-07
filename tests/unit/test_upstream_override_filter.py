"""D3-04 upstream filter + placement-remainder selection (03-05 Task 1).

``batch.select_remainder`` yields the Tier-2 PLACEMENT input set: unique keep
objects that still lack a Tier-1 (``tier='rule'``) placement row AND are neither
``objects.sensitive=1`` (FR-S11) nor Time-Machine-only members (FR-C10). The two
forced-override populations must NEVER appear — that is the D3-04 invariant the
LLM's decision space depends on.

Fixture-backed: the deterministic ``m1_catalog`` already carries a sensitive
object (``scanned-passport``) and a Time Machine member (``tm-member-doc``); the
test adds one keep-but-unplaced remainder object (``old-backup-zip``, an
``archives`` kind Tier-1 never places) so the placement remainder is non-empty.
"""

from __future__ import annotations

import blake3

from diskarchiver.catalog.writer import CatalogWriter
from diskarchiver.classify import placement_rules
from diskarchiver.config import load_rule_pack
from diskarchiver.llm import batch


def _digest(label: str) -> bytes:
    return blake3.blake3(label.encode("utf-8")).digest()


def _add_keep(conn, label: str) -> None:
    """Add an approved disposition keep row for ``label`` (a genuine keep object)."""
    conn.execute(
        "INSERT INTO classifications "
        "(hash, stage, tier, source, category, confidence, input_digest, status, created_at) "
        "VALUES (?, 'disposition', 'rule', 'rule:default-keep', 'keep', NULL, NULL, "
        "'approved', '2026-07-07T00:00:00Z') "
        "ON CONFLICT(hash, stage, tier, source) DO NOTHING",
        (_digest(label),),
    )
    conn.commit()


def _place(conn) -> None:
    categories = load_rule_pack("categories").sections
    writer = CatalogWriter(conn)
    writer.start()
    try:
        placement_rules.place_objects_tier1(conn, writer, categories)
    finally:
        writer.close()
    conn.commit()


def _ids(items) -> set[str]:
    return {i["id"] for i in items}


def test_remainder_excludes_sensitive_and_time_machine(m1_catalog) -> None:
    _add_keep(m1_catalog, "old-backup-zip")
    _place(m1_catalog)

    items = batch.select_remainder(m1_catalog)
    ids = _ids(items)

    # D3-04: the sensitive object and the Time Machine member never appear.
    assert _digest("scanned-passport").hex() not in ids
    assert _digest("tm-member-doc").hex() not in ids


def test_remainder_includes_keep_but_unplaced_object(m1_catalog) -> None:
    _add_keep(m1_catalog, "old-backup-zip")
    _place(m1_catalog)

    items = batch.select_remainder(m1_catalog)
    ids = _ids(items)

    # old-backup-zip is a keep object Tier-1 could not place (archives → "") — it IS
    # the placement remainder.
    assert _digest("old-backup-zip").hex() in ids
    # Its item carries the FR-Q4 provenance signal (a ranked directory list).
    item = next(i for i in items if i["id"] == _digest("old-backup-zip").hex())
    assert item["stage"] == "placement"
    assert isinstance(item["directories"], list)
    assert item["size"] == 12_000_000
    assert "excerpt" not in item  # the CAS excerpt is attached later, in tier2.py


def test_remainder_excludes_tier1_placed_objects(m1_catalog) -> None:
    _add_keep(m1_catalog, "old-backup-zip")
    _place(m1_catalog)

    items = batch.select_remainder(m1_catalog)
    ids = _ids(items)

    # photo-canon-raw and quarterly-report both carry a Tier-1 placement row.
    assert _digest("photo-canon-raw").hex() not in ids
    assert _digest("quarterly-report").hex() not in ids
