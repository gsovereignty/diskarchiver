"""Integration tests for the Tier-1 coverage harness + D3-12 taxonomy-fit report (03-03).

Fixture-driven against the deterministic ``m1_catalog`` corpus (no real model, no
real drive). Ground truth over that corpus, hand-computed:

  * disposition ``keep`` verdicts (no ``skip:*``): ``photo-canon-raw``,
    ``quarterly-report``, ``scanned-passport``, ``tm-member-doc`` → 4 keep objects.
  * of those, Tier-1 places: ``photo-canon-raw`` (image_raw → memories/photos) and
    ``quarterly-report`` (docs in finance/ → documents). ``scanned-passport``
    (image_raster, unmapped) and ``tm-member-doc`` (docs, no path token) are NOT
    placed → coverage = 2/4 = 50%.
  * the engine places 7 rows overall across four buckets (memories×2, documents×3,
    correspondence×1, library×1).
"""

from __future__ import annotations

import os

import blake3
import pytest

from diskarchiver import config
from diskarchiver.catalog.writer import CatalogWriter
from diskarchiver.classify import coverage
from diskarchiver.classify import placement_rules as pr


def _categories() -> dict:
    return config.load_rule_pack("categories").sections


def _digest(label: str) -> bytes:
    return blake3.blake3(label.encode("utf-8")).digest()


def _place(conn) -> None:
    """Run the Tier-1 engine over the fixture through the single writer."""
    writer = CatalogWriter(conn)
    writer.start()
    pr.place_objects_tier1(conn, writer, _categories())
    writer.close()
    conn.commit()


# ── FR-C2 coverage ─────────────────────────────────────────────────────────────


def test_coverage_pct_is_placed_over_keep(m1_catalog) -> None:
    _place(m1_catalog)
    cov = coverage.tier1_coverage(m1_catalog)
    assert cov["total_keep"] == 4
    assert cov["placed"] == 2
    assert cov["remainder"] == 2
    # coverage_pct equals the hand-computed placed/total ratio (as a percentage).
    assert cov["coverage_pct"] == pytest.approx(2 / 4 * 100.0)
    assert cov["meets_target"] is False  # 50% < 80% on this synthetic corpus


def test_coverage_is_zero_before_any_placement(m1_catalog) -> None:
    cov = coverage.tier1_coverage(m1_catalog)
    assert cov["placed"] == 0
    assert cov["coverage_pct"] == 0.0  # no ZeroDivisionError on an unplaced catalog
    assert cov["per_bucket"] == []


def test_per_bucket_volume_breakdown(m1_catalog) -> None:
    _place(m1_catalog)
    cov = coverage.tier1_coverage(m1_catalog)
    by_bucket = {b["bucket"]: b for b in cov["per_bucket"]}
    assert set(by_bucket) == {"memories", "documents", "correspondence", "library"}
    assert by_bucket["memories"]["objects"] == 2
    assert by_bucket["documents"]["objects"] == 3
    assert by_bucket["correspondence"]["objects"] == 1
    assert by_bucket["library"]["objects"] == 1
    # bytes aggregate the object sizes of the placed hashes (photo-canon + photo-nikon).
    assert by_bucket["memories"]["bytes"] == 4_500_000 + 5_200_000


# ── D3-12 taxonomy-fit report ────────────────────────────────────────────────


def test_taxonomy_fit_lists_needs_review_without_inventing(m1_catalog) -> None:
    _place(m1_catalog)
    report = coverage.taxonomy_fit_report(m1_catalog)
    sample = report["needs_review_sample"]
    assert sample, "expected poorly-fitting (top-level-only) placements in the sample"
    # At least one object placed at a bucket with NO enumerated second-level folder.
    assert any(s["second_level"] is None for s in sample)
    # quarterly-report lands at plain 'documents' (Tier-1 assigns no second level).
    quarterly = _digest("quarterly-report").hex()
    assert any(s["hash"] == quarterly and s["bucket"] == "documents" for s in sample)
    # The report NEVER invents a folder: every sampled category is exactly a value
    # the engine wrote, and every bucket is one of the frozen nine.
    placed_cats = {
        row[0]
        for row in m1_catalog.execute(
            "SELECT DISTINCT category FROM classifications "
            "WHERE stage='placement' AND tier='rule'"
        )
    }
    for s in sample:
        assert s["category"] in placed_cats
        assert s["bucket"] in pr.NINE_BUCKETS


def test_second_level_folders_parsed_from_config_not_hardcoded(m1_catalog) -> None:
    _place(m1_catalog)
    report = coverage.taxonomy_fit_report(m1_catalog)
    by_bucket = {b["bucket"]: b for b in report["buckets"]}
    # Brace form (documents/library/sensitive/date-uncertain) + indented form (memories).
    assert set(by_bucket["documents"]["enumerated_second_level"]) >= {
        "finance", "legal", "medical", "education",
        "work", "property", "identity", "personal",
    }
    assert set(by_bucket["memories"]["enumerated_second_level"]) >= {
        "photos", "videos", "audio", "memorabilia",
    }
    assert set(by_bucket["library"]["enumerated_second_level"]) >= {
        "music", "ebooks", "movies-tv", "software", "games",
    }
    # A variable-placeholder bucket (correspondence/<person-or-account>) enumerates none.
    assert by_bucket["correspondence"]["enumerated_second_level"] == []


def test_placement_with_matching_second_level_is_not_flagged(m1_catalog) -> None:
    _place(m1_catalog)
    report = coverage.taxonomy_fit_report(m1_catalog)
    flagged = {s["hash"] for s in report["needs_review_sample"]}
    # memories/photos and library/software each carry an ENUMERATED second level.
    assert _digest("photo-canon-raw").hex() not in flagged
    assert _digest("installer-setup").hex() not in flagged


def test_report_is_read_only(m1_catalog) -> None:
    _place(m1_catalog)
    from diskarchiver.catalog import db

    # Re-open read-only: any write inside the harness would raise.
    (dbfile,) = [
        f for _s, n, f in m1_catalog.execute("PRAGMA database_list") if n == "main"
    ][:1] or [None]
    assert dbfile
    ro = db.connect_readonly(dbfile)
    try:
        coverage.tier1_coverage(ro)
        coverage.taxonomy_fit_report(ro)
    finally:
        ro.close()


# ── D3-12 real-corpus hook (skipped when no real catalog is configured) ────────


@pytest.mark.slow
def test_coverage_against_real_catalog_if_configured() -> None:
    """Run the same harness against a real catalog when one is configured.

    The D3-12 ≥80% sanity-check against the real M1 corpus is human-verified at
    end-of-phase; this hook wires the automation. Skipped (never fails CI) unless
    ``DISKARCHIVER_REAL_CATALOG`` points at an existing catalog file.
    """
    real = os.environ.get("DISKARCHIVER_REAL_CATALOG")
    if not real or not os.path.isfile(real):
        pytest.skip("no real catalog configured (set DISKARCHIVER_REAL_CATALOG)")

    from diskarchiver.catalog import db

    conn = db.connect_readonly(real)
    try:
        cov = coverage.tier1_coverage(conn)
        report = coverage.taxonomy_fit_report(conn)
    finally:
        conn.close()
    assert 0.0 <= cov["coverage_pct"] <= 100.0
    assert "buckets" in report
