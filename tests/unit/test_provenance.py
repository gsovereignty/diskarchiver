"""Unit tests for FR-Q4 path-provenance aggregation (Plan 03-02).

Covers the three pinned behaviors:

  * ``ranked_dirs(conn, hash)`` returns the parent directories a hash was sighted
    under, ranked by sighting frequency, ties broken by name for determinism;
  * sightings marked missing (``missing_since_scan_id`` NOT NULL) are excluded;
  * the function runs over a READ-ONLY connection and issues only SELECTs — no
    write, no filesystem/source access (DD-2 / FR-P5).
"""

from __future__ import annotations

import blake3

from diskarchiver.catalog import db
from diskarchiver.classify import provenance


def _digest(label: str) -> bytes:
    return blake3.blake3(label.encode("utf-8")).digest()


def _catalog_path(conn) -> str:
    for _seq, name, file in conn.execute("PRAGMA database_list").fetchall():
        if name == "main" and file:
            return file
    raise AssertionError("no main database file")


def _ro(conn):
    return db.connect_readonly(_catalog_path(conn))


def test_ranked_dirs_ranks_repeated_parent_first(m1_catalog) -> None:
    # quarterly-report is sighted at finance/quarterly-report.docx on both drives.
    ro = _ro(m1_catalog)
    try:
        ranked = provenance.ranked_dirs(ro, _digest("quarterly-report"))
    finally:
        ro.close()
    assert ranked == [("finance", 2)]


def test_ranked_dirs_ties_broken_by_name(m1_catalog) -> None:
    # photo-canon-raw: photos/ (drive 1) and backup/photos/ (drive 2) — both once.
    ro = _ro(m1_catalog)
    try:
        ranked = provenance.ranked_dirs(ro, _digest("photo-canon-raw"))
    finally:
        ro.close()
    assert ranked == [("backup/photos", 1), ("photos", 1)]


def test_ranked_dirs_excludes_missing_sightings(m1_catalog) -> None:
    h = _digest("photo-canon-raw")
    # Retire the backup/photos sighting (missing_since_scan_id NOT NULL).
    m1_catalog.execute(
        "UPDATE files SET missing_since_scan_id = scan_id WHERE path = ?",
        ("backup/photos/IMG_0001.dng",),
    )
    m1_catalog.commit()
    ro = _ro(m1_catalog)
    try:
        ranked = provenance.ranked_dirs(ro, h)
    finally:
        ro.close()
    assert ranked == [("photos", 1)]


def test_runs_over_readonly_connection_selects_only(m1_catalog) -> None:
    # A read-only connection would raise on any write, so a clean result proves
    # ranked_dirs issues only SELECTs (no write, no source access).
    ro = _ro(m1_catalog)
    try:
        result = provenance.ranked_dirs(ro, _digest("household-budget"))
    finally:
        ro.close()
    assert result == [("invoices", 2)]


def test_provenance_for_hashes_batch_keyed_by_hex(m1_catalog) -> None:
    hashes = [_digest("quarterly-report"), _digest("photo-canon-raw")]
    ro = _ro(m1_catalog)
    try:
        batch = provenance.provenance_for_hashes(ro, hashes)
    finally:
        ro.close()
    assert batch[_digest("quarterly-report").hex()] == [("finance", 2)]
    assert batch[_digest("photo-canon-raw").hex()] == [
        ("backup/photos", 1),
        ("photos", 1),
    ]
