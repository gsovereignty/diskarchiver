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


def test_stratified_sample_spans_kinds_and_is_deterministic() -> None:
    """``_stratified_sample`` takes a representative round-robin sample across kinds
    (not the first-N — which by hash order would be one kind), returns a
    hash-ordered subset (NFR-2 resume-stable), and is deterministic across runs."""
    import sqlite3

    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE files (hash BLOB, kind TEXT, missing_since_scan_id INTEGER)")
    rows = (
        [(_digest(f"img-{i:02d}"), "image", None) for i in range(12)]
        + [(_digest(f"doc-{i:02d}"), "document", None) for i in range(4)]
        + [(_digest(f"aud-{i:02d}"), "audio", None) for i in range(2)]
    )
    conn.executemany(
        "INSERT INTO files (hash, kind, missing_since_scan_id) VALUES (?,?,?)", rows
    )
    conn.commit()

    hashes = sorted(r[0] for r in rows)  # the hash-ordered remainder
    picked = batch._stratified_sample(conn, hashes, 6)

    assert len(picked) == 6
    assert picked == sorted(picked)  # hash-ordered → batch/resume keys reproducible
    kinds = {conn.execute(batch._KIND_FOR_HASH_SQL, (h,)).fetchone()[0] for h in picked}
    assert kinds == {"image", "document", "audio"}  # every present kind represented
    assert batch._stratified_sample(conn, hashes, 6) == picked  # deterministic


def test_select_remainder_limit_none_returns_full_set(m1_catalog) -> None:
    """``limit=None`` is the unchanged full-remainder behaviour (no sampling)."""
    _add_keep(m1_catalog, "old-backup-zip")
    _place(m1_catalog)

    assert _ids(batch.select_remainder(m1_catalog, limit=None)) == _ids(
        batch.select_remainder(m1_catalog)
    )
