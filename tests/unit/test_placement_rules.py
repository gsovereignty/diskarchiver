"""Unit tests for the Tier-1 placement engine (Plan 03-02, FR-C2).

Covers the five behaviors the plan pins down:

  * a kind that maps to a taxonomy bucket in ``tier1_category_map`` produces one
    ``stage='placement' tier='rule'`` row (``executables_installers`` →
    ``library/software``), with a ``rule:<id>`` source and ``dest_suggestion`` set;
  * a kind that maps to ``""`` (docs_*, archives|disk_images) — with no path
    signal — produces NO Tier-1 row (it is the Tier-2 remainder);
  * :func:`place` guards the closed nine-bucket vocabulary — a category outside
    the frozen nine raises ``ValueError`` and can never reach the catalog;
  * a document-family object in a ``finance/``-style directory is rerouted to
    ``documents`` by a path-signal rule, but a camera/raster image in the same
    directory is NEVER rerouted by a path token;
  * a re-run is idempotent (DELETE-then-UPSERT): a single row per (hash, source).
"""

from __future__ import annotations

import blake3

from diskarchiver import config
from diskarchiver.catalog.writer import CatalogWriter
from diskarchiver.classify import placement_rules as pr

_NINE = {
    "memories",
    "documents",
    "correspondence",
    "projects",
    "library",
    "sensitive",
    "backups",
    "date-uncertain",
    "_meta",
}


def _categories() -> dict:
    return config.load_rule_pack("categories").sections


def _digest(label: str) -> bytes:
    return blake3.blake3(label.encode("utf-8")).digest()


def _place(conn, categories: dict) -> int:
    w = CatalogWriter(conn)
    w.start()
    n = pr.place_objects_tier1(conn, w, categories)
    w.close()
    conn.commit()
    return n


def _rows(conn, h: bytes) -> list[tuple]:
    return conn.execute(
        "SELECT category, source, dest_suggestion, status FROM classifications "
        "WHERE hash=? AND stage='placement' AND tier='rule'",
        (h,),
    ).fetchall()


# ── closed-vocabulary guard ─────────────────────────────────────────────────────
def test_nine_buckets_are_the_frozen_top_level_set() -> None:
    assert pr.NINE_BUCKETS == frozenset(_NINE)


def test_place_guard_accepts_a_nine_bucket_path() -> None:
    assert pr.place("library/software") == "library/software"
    assert pr.place("documents") == "documents"
    assert pr.place("memories/photos") == "memories/photos"


def test_place_guard_rejects_a_non_bucket() -> None:
    import pytest

    with pytest.raises(ValueError):
        pr.place("not-a-bucket")
    with pytest.raises(ValueError):
        pr.place("nonsense/photos")


# ── pure per-object classification + deterministic precedence ───────────────────
def test_kind_rule_places_executables_to_library_software() -> None:
    tier1 = _categories()["tier1_category_map"]
    result = pr.classify_object("executables_installers", {"software"}, tier1)
    assert result == ("rule:tier1:executables_installers", "library/software")


def test_empty_destination_kind_is_tier2_remainder() -> None:
    tier1 = _categories()["tier1_category_map"]
    # docs_* and archives|disk_images map to "" — no Tier-1 destination, no path signal.
    assert pr.classify_object("docs_office", {"random"}, tier1) is None
    assert pr.classify_object("archives", {"archives"}, tier1) is None


def test_path_signal_reroutes_doc_family_only() -> None:
    tier1 = _categories()["tier1_category_map"]
    # A document in finance/ → documents (path-signal rule).
    assert pr.classify_object("docs_office", {"finance"}, tier1) == (
        "rule:tier1:path:finance",
        "documents",
    )
    # A raster image in finance/ is NEVER rerouted by a path token.
    assert pr.classify_object("image_raster", {"finance"}, tier1) is None


def test_path_signal_precedence_is_deterministic() -> None:
    tier1 = _categories()["tier1_category_map"]
    a = pr.classify_object("docs_office", {"finance/a", "medical/b"}, tier1)
    b = pr.classify_object("docs_office", {"medical/b", "finance/a"}, tier1)
    assert a == b == ("rule:tier1:path:finance", "documents")


def test_path_token_matches_whole_segment_not_substring() -> None:
    # WR-02: a path-signal token must match a whole path SEGMENT, never as an
    # unbounded substring. 'tax' inside 'taxonomy' (and 'legal' inside
    # 'paralegal') no longer falsely reroutes a document to 'documents'.
    tier1 = _categories()["tier1_category_map"]
    assert pr.classify_object("docs_office", {"taxonomy/notes"}, tier1) is None
    assert pr.classify_object("docs_office", {"my-syntax-guide"}, tier1) is None
    assert pr.classify_object("docs_office", {"paralegal/memos"}, tier1) is None
    # A real whole-segment token hit still places (the token IS a path segment).
    assert pr.classify_object("docs_office", {"tax"}, tier1) == (
        "rule:tier1:path:tax",
        "documents",
    )
    assert pr.classify_object("docs_office", {"records/2023/tax"}, tier1) == (
        "rule:tier1:path:tax",
        "documents",
    )


# ── engine over the m1_catalog fixture ──────────────────────────────────────────
def test_executables_installer_gets_exactly_one_row(m1_catalog) -> None:
    _place(m1_catalog, _categories())
    rows = _rows(m1_catalog, _digest("installer-setup"))
    assert len(rows) == 1
    category, source, dest_suggestion, status = rows[0]
    assert category == "library/software"
    assert source == "rule:tier1:executables_installers"
    assert dest_suggestion == "library/software"
    assert status == "proposed"


def test_archive_and_signal_less_doc_get_no_tier1_row(m1_catalog) -> None:
    _place(m1_catalog, _categories())
    # archives → "" and not a doc family → no row.
    assert _rows(m1_catalog, _digest("old-backup-zip")) == []
    # a docs object under Backups.backupdb/Latest/ has no path token → no row.
    assert _rows(m1_catalog, _digest("tm-member-doc")) == []


def test_docs_pathsignal_placed_and_image_not_rerouted(m1_catalog) -> None:
    _place(m1_catalog, _categories())
    # quarterly-report lives in finance/ → documents.
    rows = _rows(m1_catalog, _digest("quarterly-report"))
    assert len(rows) == 1
    assert rows[0][0] == "documents"
    assert rows[0][1] == "rule:tier1:path:finance"
    # scanned-passport is a raster image in invoices/ — never rerouted to documents.
    passport = _rows(m1_catalog, _digest("scanned-passport"))
    assert all(r[0] != "documents" for r in passport)
    assert passport == []


def test_no_category_ever_outside_the_nine_buckets(m1_catalog) -> None:
    _place(m1_catalog, _categories())
    cats = m1_catalog.execute(
        "SELECT DISTINCT category FROM classifications WHERE stage='placement' AND tier='rule'"
    ).fetchall()
    assert cats  # placement did produce rows
    for (category,) in cats:
        assert category.split("/", 1)[0] in _NINE


def test_coverage_count(m1_catalog) -> None:
    n = _place(m1_catalog, _categories())
    (rows,) = m1_catalog.execute(
        "SELECT COUNT(*) FROM classifications WHERE stage='placement' AND tier='rule'"
    ).fetchone()
    # image_raw×2 + email + executables_installers + 3 path-signal docs = 7.
    assert n == 7
    assert rows == 7


def test_place_is_idempotent_no_accretion(m1_catalog) -> None:
    cats = _categories()
    _place(m1_catalog, cats)
    _place(m1_catalog, cats)  # re-run
    (rows,) = m1_catalog.execute(
        "SELECT COUNT(*) FROM classifications WHERE hash=? AND stage='placement' AND tier='rule'",
        (_digest("quarterly-report"),),
    ).fetchone()
    assert rows == 1
    (total,) = m1_catalog.execute(
        "SELECT COUNT(*) FROM classifications WHERE stage='placement' AND tier='rule'"
    ).fetchone()
    assert total == 7
