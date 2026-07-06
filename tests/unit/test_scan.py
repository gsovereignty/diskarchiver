"""Unit/integration tests for the thin scan pipeline (walk + blake3 + writer).

Covers FR-S1 (read-only ordered walk with symlink safety) and FR-S2 (BLAKE3-256
full-content hashing) plus the single-writer wiring (Pattern 1): rows land in the
catalog only through the Plan 01-01 ``CatalogWriter``.
"""

from __future__ import annotations

import os
import sqlite3
import unicodedata

import blake3

from diskarchiver.catalog.writer import CatalogWriter
from diskarchiver.scan import hasher, pipeline, walk


def _independent_digest(path: str) -> bytes:
    h = blake3.blake3()
    with open(path, "rb") as fh:
        h.update(fh.read())
    return h.digest()


# ── hasher (FR-S2) ────────────────────────────────────────────────────────────
def test_hash_file_matches_independent_recompute(tmp_path):
    p = tmp_path / "small.bin"
    p.write_bytes(b"the quick brown fox\n" * 3)
    digest = hasher.hash_file(os.fspath(p), p.stat().st_size)
    assert isinstance(digest, bytes)
    assert len(digest) == 32  # BLAKE3-256
    assert digest == _independent_digest(os.fspath(p))


def test_hash_file_large_uses_multithread_cutoff_and_is_correct(tmp_path):
    # A file above the 8 MiB cutoff exercises the multithreaded path; the digest
    # must still equal an independent single-thread recompute.
    p = tmp_path / "big.bin"
    p.write_bytes(b"\xa5" * (9 * 1024 * 1024))
    size = p.stat().st_size
    assert size >= hasher.DEFAULT_MULTITHREAD_CUTOFF_BYTES
    digest = hasher.hash_file(os.fspath(p), size)
    assert digest == _independent_digest(os.fspath(p))


def test_hash_file_empty(tmp_path):
    p = tmp_path / "empty.bin"
    p.write_bytes(b"")
    digest = hasher.hash_file(os.fspath(p), 0)
    assert digest == _independent_digest(os.fspath(p))


# ── walk (FR-S1) ────────────────────────────────────────────────────────────
def test_walk_is_byte_lexicographic_and_symlink_safe(synthetic_tree, fake_platform):
    entries = list(walk.walk(os.fspath(synthetic_tree), fake_platform))
    by_path = {e.path: e for e in entries}

    # Regular files (incl. the NFD-named and empty ones) are present & flagged for hashing.
    assert by_path["small.txt"].is_regular
    assert by_path["empty.bin"].is_regular
    assert by_path["big.bin"].is_regular
    assert by_path["docs/notes.md"].is_regular  # subdirectory recursed, '/'-joined

    # Paths are NFC-normalized.
    cafe_nfc = unicodedata.normalize("NFC", "café.txt")
    assert cafe_nfc in by_path
    assert by_path[cafe_nfc].path == unicodedata.normalize("NFC", by_path[cafe_nfc].path)

    # Symlinks are RECORDED and FLAGGED but never traversed (not marked regular).
    valid_link = by_path["link_to_small.txt"]
    broken_link = by_path["broken.link"]
    assert valid_link.flags & walk.FLAG_SYMLINK
    assert broken_link.flags & walk.FLAG_SYMLINK
    assert not valid_link.is_regular
    assert not broken_link.is_regular

    # Directory rows are not yielded as files.
    assert "docs" not in by_path

    # Deterministic byte-lexicographic order among top-level siblings.
    top = [e.path for e in entries if "/" not in e.path]
    assert top == sorted(top, key=os.fsencode)

    # birthtime came from the platform adapter (thin FR-S1).
    assert by_path["small.txt"].birthtime == "2020-01-01T00:00:00Z"


# ── pipeline (FR-S1 + FR-S2 + single writer) ───────────────────────────────────
def _seed_drive(conn: sqlite3.Connection) -> tuple[int, int]:
    now = "2026-07-06T00:00:00Z"
    device_id = conn.execute(
        "INSERT INTO devices (slug, physical_desc, created_at, updated_at) VALUES (?,?,?,?)",
        ("d01", "black WD usb", now, now),
    ).lastrowid
    drive_id = conn.execute(
        "INSERT INTO drives (device_id, slug, media_kind, created_at, updated_at) "
        "VALUES (?,?,?,?,?)",
        (device_id, "d01a", "flash", now, now),
    ).lastrowid
    scan_id = conn.execute(
        "INSERT INTO scans (drive_id, started_at, status, tool_version) VALUES (?,?,?,?)",
        (drive_id, now, "running", "0.1.0"),
    ).lastrowid
    conn.commit()
    return drive_id, scan_id


def test_pipeline_walks_and_hashes_through_single_writer(
    tmp_catalog, synthetic_tree, fake_platform
):
    drive_id, scan_id = _seed_drive(tmp_catalog)

    writer = CatalogWriter(tmp_catalog, batch_rows=10, batch_seconds=0.1)
    writer.start()
    stats = pipeline.scan_drive(
        writer,
        drive_id=drive_id,
        scan_id=scan_id,
        root=os.fspath(synthetic_tree),
        platform=fake_platform,
    )
    writer.close()

    assert stats.files_seen >= 1
    assert stats.bytes_hashed > 0

    # At least one real regular file landed with a non-NULL BLAKE3 hash.
    (hashed,) = tmp_catalog.execute(
        "SELECT count(*) FROM files WHERE drive_id=? AND hash IS NOT NULL", (drive_id,)
    ).fetchone()
    assert hashed >= 1

    # The stored hash matches an independent recompute of the real file.
    row = tmp_catalog.execute(
        "SELECT hash FROM files WHERE drive_id=? AND path='small.txt'", (drive_id,)
    ).fetchone()
    assert row[0] == _independent_digest(os.fspath(synthetic_tree / "small.txt"))

    # Symlinks were recorded but not hashed.
    (link_hash,) = tmp_catalog.execute(
        "SELECT hash FROM files WHERE drive_id=? AND path='link_to_small.txt'", (drive_id,)
    ).fetchone()
    assert link_hash is None
