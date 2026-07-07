"""Correctness suite for the cross-drive dedup + novelty report functions (02-14).

These tests are FIXTURE-DRIVEN (SPEC §8.4, FR-Q1/Q2/Q3): they do NOT consume live
``capture``/``ingest`` output. The primary vehicle is a small, fully-known inline
multi-drive catalog whose every duplicate-factor / novelty / drift figure is
hand-computed below, so each ``dedup.reports`` function can be asserted against an
exact ground truth. A second test cross-checks the same functions against the
shared synthetic corpus authored in 02-03 (``multi_drive_catalog`` fixture).

Known inline profile (3 drives, 4 distinct objects O1..O4):

  * O1 (size 100) sighted on drive-a, drive-b (twice, two basenames), drive-c
    (renamed) → on all 3 drives, the largest duplicate group.
  * O2 (size 200) sighted on drive-a + drive-b → on 2 drives.
  * O3 (size 50)  sighted on drive-b ONLY as ``backup.zip`` → novel to drive-b.
  * O4 (size 70)  sighted on drive-c ONLY as ``backup.zip`` → novel to drive-c.

Derived facts (see per-assert comments): 8 sightings, 4 objects; drive-a is a
PURE COPY (zero novelty); ``backup.zip`` is same-name-different-content; O1 is
same-content-different-name.
"""

from __future__ import annotations

import os

import pytest

from diskarchiver.catalog import db, migrations
from diskarchiver.dedup import reports

NOW = "2026-07-07T00:00:00Z"

# Distinct, deterministic 32-byte BLAKE3-shaped digests.
O1 = b"\x01" * 32
O2 = b"\x02" * 32
O3 = b"\x03" * 32
O4 = b"\x04" * 32

# (drive_slug, path, hash, size) — every sighting in the known profile.
_SIGHTINGS = [
    ("drive-a", "media/photo.jpg", O1, 100),
    ("drive-a", "docs/doc.pdf", O2, 200),
    ("drive-b", "media/photo.jpg", O1, 100),
    ("drive-b", "media/photo_backup.jpg", O1, 100),  # within-drive 2nd sighting
    ("drive-b", "docs/doc.pdf", O2, 200),
    ("drive-b", "arch/backup.zip", O3, 50),
    ("drive-c", "media/photo_renamed.jpg", O1, 100),  # O1 under a 3rd basename
    ("drive-c", "stuff/backup.zip", O4, 70),  # same name, different content vs O3
]


def _seed_known_profile(conn) -> dict[str, int]:
    """Insert the known 3-drive profile; return {slug: drive_id}."""
    drive_ids: dict[str, int] = {}
    for slug in ("drive-a", "drive-b", "drive-c"):
        dev_id = conn.execute(
            "INSERT INTO devices (slug, physical_desc, created_at, updated_at) "
            "VALUES (?,?,?,?)",
            (f"{slug}-dev", f"synthetic {slug}", NOW, NOW),
        ).lastrowid
        drive_id = conn.execute(
            "INSERT INTO drives (device_id, slug, media_kind, created_at, updated_at) "
            "VALUES (?,?,?,?,?)",
            (dev_id, slug, "flash", NOW, NOW),
        ).lastrowid
        scan_id = conn.execute(
            "INSERT INTO scans (drive_id, started_at, status, tool_version) VALUES (?,?,?,?)",
            (drive_id, NOW, "complete", "test"),
        ).lastrowid
        drive_ids[slug] = int(drive_id)
        drive_ids[f"{slug}:scan"] = int(scan_id)

    for slug, path, digest, size in _SIGHTINGS:
        conn.execute(
            "INSERT INTO files (drive_id, first_scan_id, scan_id, path, size, mtime, "
            "birthtime, hash, flags) VALUES (?,?,?,?,?,?,?,?,0)",
            (
                drive_ids[slug],
                drive_ids[f"{slug}:scan"],
                drive_ids[f"{slug}:scan"],
                path,
                size,
                NOW,
                NOW,
                digest,
                0,
            ),
        )
    # objects mirrors the distinct catalog content (realism; reports derive from views).
    conn.execute(
        "INSERT INTO objects (hash, size) "
        "SELECT DISTINCT hash, size FROM files WHERE hash IS NOT NULL "
        "ON CONFLICT(hash) DO NOTHING"
    )
    conn.commit()
    return drive_ids


@pytest.fixture
def known_catalog(tmp_path):
    """A read-only WAL connection over the seeded known-profile catalog."""
    catalog_path = tmp_path / "catalog.sqlite"
    rw = db.connect(os.fspath(catalog_path))
    migrations.apply(rw)
    _seed_known_profile(rw)
    rw.close()
    conn = db.connect_readonly(os.fspath(catalog_path))
    try:
        yield conn
    finally:
        conn.close()


# ── FR-Q2: overall duplicate factor ───────────────────────────────────────────


def test_overall_duplicate_factor(known_catalog):
    got = reports.overall_duplicate_factor(known_catalog)
    assert got["total_sightings"] == 8  # all files rows with a non-null hash
    assert got["distinct_objects"] == 4  # O1..O4
    assert got["count_factor"] == pytest.approx(8 / 4)
    assert got["total_bytes"] == 920  # 300 + 450 + 170 over every sighting
    assert got["unique_bytes"] == 420  # 100 + 200 + 50 + 70, one rep per object
    assert got["byte_factor"] == pytest.approx(920 / 420)


# ── FR-Q2: per-drive duplicate factor ─────────────────────────────────────────


def test_per_drive_duplicate_factor(known_catalog):
    rows = {r["slug"]: r for r in reports.per_drive_duplicate_factor(known_catalog)}
    assert set(rows) == {"drive-a", "drive-b", "drive-c"}

    a = rows["drive-a"]
    assert (a["sightings"], a["distinct_objects"]) == (2, 2)
    assert a["dup_factor"] == pytest.approx(1.0)
    assert a["bytes_total"] == 300
    assert a["bytes_elsewhere"] == 300  # both O1, O2 live on another drive
    assert a["elsewhere_fraction"] == pytest.approx(1.0)

    b = rows["drive-b"]
    assert (b["sightings"], b["distinct_objects"]) == (4, 3)  # O1 sighted twice
    assert b["dup_factor"] == pytest.approx(4 / 3)
    assert b["bytes_total"] == 350  # distinct: O1 100 + O2 200 + O3 50
    assert b["bytes_elsewhere"] == 300  # O1 + O2 elsewhere; O3 is novel
    assert b["elsewhere_fraction"] == pytest.approx(300 / 350)

    c = rows["drive-c"]
    assert (c["sightings"], c["distinct_objects"]) == (2, 2)
    assert c["bytes_total"] == 170  # O1 100 + O4 70
    assert c["bytes_elsewhere"] == 100  # only O1 elsewhere; O4 is novel
    assert c["elsewhere_fraction"] == pytest.approx(100 / 170)


# ── FR-Q2: largest duplicate groups ───────────────────────────────────────────


def test_largest_duplicate_groups_ordered_with_wasted_bytes(known_catalog):
    groups = reports.largest_duplicate_groups(known_catalog)
    # Only O1 and O2 are sighted on >1 drive (v_dupes); O3/O4 are single-drive.
    assert [g["hash"] for g in groups] == [O1.hex(), O2.hex()]
    o1, o2 = groups
    assert (o1["copies"], o1["size"], o1["wasted_bytes"]) == (3, 100, 200)  # 100*(3-1)
    assert o1["sighting_count"] == 4  # O1 sighted 4 times overall
    assert (o2["copies"], o2["size"], o2["wasted_bytes"]) == (2, 200, 200)  # 200*(2-1)


def test_largest_duplicate_groups_honors_limit(known_catalog):
    assert len(reports.largest_duplicate_groups(known_catalog, limit=1)) == 1


# ── FR-Q2 / G2: per-drive novelty (the carousel signal) ────────────────────────


def test_drive_novelty_and_pure_copy(known_catalog):
    rows = {r["slug"]: r for r in reports.drive_novelty(known_catalog)}

    # drive-a holds only objects present elsewhere → ZERO novelty → pure copy.
    a = rows["drive-a"]
    assert a["objects_total"] == 2
    assert a["bytes_total"] == 300
    assert a["novel_objects"] == 0
    assert a["novel_bytes"] == 0
    assert a["pure_copy"] is True

    b = rows["drive-b"]
    assert b["novel_objects"] == 1  # O3
    assert b["novel_bytes"] == 50
    assert b["pure_copy"] is False

    c = rows["drive-c"]
    assert c["novel_objects"] == 1  # O4
    assert c["novel_bytes"] == 70
    assert c["pure_copy"] is False


# ── FR-Q1: object location sets ────────────────────────────────────────────────


def test_object_locations_all_and_filtered(known_catalog):
    everything = reports.object_locations(known_catalog)
    assert len(everything) == 8  # one row per (object, sighting)
    # Each row carries the sighting's drive/path/mtime (FR-Q1).
    sample = everything[0]
    assert set(sample) >= {"hash", "drive_id", "path", "size", "mtime", "birthtime"}

    only_o1 = reports.object_locations(known_catalog, hash=O1)
    assert len(only_o1) == 4  # O1's four sightings
    assert {r["hash"] for r in only_o1} == {O1.hex()}
    assert {r["path"] for r in only_o1} == {
        "media/photo.jpg",
        "media/photo_backup.jpg",
        "media/photo_renamed.jpg",
    }


# ── FR-Q3: same-content-different-name & same-name-different-content ────────────


def test_same_content_diff_name(known_catalog):
    rows = reports.same_content_diff_name(known_catalog)
    # Only O1 is sighted under ≥2 distinct basenames.
    assert [r["hash"] for r in rows] == [O1.hex()]
    assert rows[0]["name_count"] == 3
    assert set(rows[0]["names"]) == {
        "photo.jpg",
        "photo_backup.jpg",
        "photo_renamed.jpg",
    }


def test_same_name_diff_content(known_catalog):
    rows = reports.same_name_diff_content(known_catalog)
    # 'backup.zip' maps to two distinct hashes (O3 on drive-b, O4 on drive-c).
    assert [r["basename"] for r in rows] == ["backup.zip"]
    assert rows[0]["hash_count"] == 2


# ── Read-only discipline: every function issues SELECTs only ───────────────────


def test_reports_never_write(known_catalog):
    # The connection is read-only; a stray write would raise. Running every report
    # over it proves the read path never attempts a mutation (T-02-14-02).
    reports.overall_duplicate_factor(known_catalog)
    reports.per_drive_duplicate_factor(known_catalog)
    reports.largest_duplicate_groups(known_catalog)
    reports.drive_novelty(known_catalog)
    reports.object_locations(known_catalog)
    reports.same_content_diff_name(known_catalog)
    reports.same_name_diff_content(known_catalog)
    with pytest.raises(Exception):  # noqa: B017 — read-only connection rejects writes
        known_catalog.execute("INSERT INTO objects (hash, size) VALUES (?, ?)", (b"\x09" * 32, 1))


# ── Cross-check against the shared synthetic corpus (02-03) ────────────────────


def test_reports_over_shared_multi_drive_fixture(multi_drive_catalog, tmp_catalog):
    cat = multi_drive_catalog

    overall = reports.overall_duplicate_factor(tmp_catalog)
    assert overall["count_factor"] > 1.0  # the corpus has cross-drive dupes
    assert overall["byte_factor"] > 1.0

    # The largest-group set must be exactly the corpus's cross-drive dupe hashes.
    groups = reports.largest_duplicate_groups(tmp_catalog)
    assert {bytes.fromhex(g["hash"]) for g in groups} == cat.cross_drive_dupe_hashes
    assert all(g["copies"] == len(cat.drives) for g in groups)  # shared on every drive

    # Every drive carries novel (slug-tagged) content → no pure copies here.
    nov = {r["slug"]: r for r in reports.drive_novelty(tmp_catalog)}
    assert len(nov) == len(cat.drives)
    assert all(r["novel_objects"] > 0 for r in nov.values())

    # The corpus reuses basenames (e.g. notes.txt) across slug-tagged content, but
    # never one hash under two names → same-name drift present, same-content absent.
    assert reports.same_name_diff_content(tmp_catalog)
    assert reports.same_content_diff_name(tmp_catalog) == []
