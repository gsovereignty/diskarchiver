"""Unit tests for the Gate-1 skip-manifest renderer + complete file (Plan 02-10).

Covers Task 2's contract (D2-16, D2-17, §8.6.1):
  * ``build_tree`` + ``render_tree`` produce a collapsible impact-sorted DIRECTORY
    tree — a uniform skip subtree collapses to ONE line; a mixed-reason parent
    stays expanded; siblings sort by bytes descending (D2-16);
  * ``write_manifest_file`` writes the COMPLETE per-drive manifest — one line per
    skip-containing directory, EVERY such directory, never a top-N (D2-17);
  * sensitive objects / Time Machine members appear in NEITHER the render NOR the
    file, and feeding one directly to ``build_tree`` raises
    ``SensitiveInManifestError`` (T-02-10-03 defense-in-depth).
"""

from __future__ import annotations

import sqlite3

import pytest

from diskarchiver.disposition import manifest

_NOW = "2026-07-07T00:00:00Z"


# ── build_tree / render_tree (pure) ─────────────────────────────────────────────
def test_uniform_subtree_collapses_to_one_line() -> None:
    rows = [
        manifest.Sighting(1, "Backup/Windows/System32/a.dll", 100, "os", 0, None),
        manifest.Sighting(1, "Backup/Windows/System32/b.dll", 200, "os", 0, None),
        manifest.Sighting(1, "Backup/Windows/Temp/c.dll", 300, "os", 0, None),
    ]
    lines = manifest.render_tree(manifest.build_tree(rows))
    assert len(lines) == 1
    assert "Backup" in lines[0]
    assert "skip:os" in lines[0]


def test_mixed_reason_parent_stays_expanded() -> None:
    rows = [
        manifest.Sighting(1, "Backup/Windows/a.dll", 100, "os", 0, None),
        manifest.Sighting(1, "Backup/Cache/b.tmp", 50, "cache", 0, None),
    ]
    lines = manifest.render_tree(manifest.build_tree(rows))
    # Parent 'Backup' is mixed → expanded header + one collapsed line per child.
    assert len(lines) >= 3
    assert any("mixed" in ln and "Backup" in ln for ln in lines)
    assert any("skip:os" in ln for ln in lines)
    assert any("skip:cache" in ln for ln in lines)


def test_siblings_sorted_by_bytes_descending() -> None:
    rows = [
        manifest.Sighting(1, "SmallDir/x/b.bin", 10, "os", 0, None),
        manifest.Sighting(1, "BigDir/y/a.bin", 100_000, "os", 0, None),
    ]
    lines = manifest.render_tree(manifest.build_tree(rows))
    assert len(lines) == 2
    assert "BigDir" in lines[0]  # larger impact first (deterministic)
    assert "SmallDir" in lines[1]


def test_build_tree_raises_on_sensitive_sighting() -> None:
    with pytest.raises(manifest.SensitiveInManifestError):
        manifest.build_tree([manifest.Sighting(1, "d/wallet.dat", 10, "os", 1, None)])


def test_build_tree_raises_on_time_machine_member() -> None:
    with pytest.raises(manifest.SensitiveInManifestError):
        manifest.build_tree(
            [manifest.Sighting(1, "d/tm.dll", 10, "os", 0, "backup:time-machine")]
        )


# ── write_manifest_file / proposed_skips (catalog-backed) ───────────────────────
def test_manifest_file_lists_every_skip_directory(tmp_catalog: sqlite3.Connection) -> None:
    drive, scan = _seed_drive(tmp_catalog)
    # More distinct skip directories than any plausible top-N (D2-17 completeness).
    n_dirs = 37
    for i in range(n_dirs):
        h = bytes([i % 251]) + b"\x40" * 31
        _add_skip(tmp_catalog, drive, scan, f"Backup/dir{i:02d}/f.dll", h, "os")
    path = manifest.write_manifest_file(tmp_catalog, drive, "d1")
    assert path.exists()
    data_lines = [
        ln
        for ln in path.read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.startswith("#")
    ]
    # The complete manifest lists EVERY skip-containing directory (no truncation):
    # line count == the distinct skip-directory count queried from the catalog.
    expected = _distinct_skip_dirs(tmp_catalog, drive)
    assert len(data_lines) == expected
    assert expected == n_dirs  # sanity: one dir per file here


def test_manifest_excludes_sensitive_object(tmp_catalog: sqlite3.Connection) -> None:
    drive, scan = _seed_drive(tmp_catalog)
    keep_dir_h = b"\x50" * 32
    sensitive_h = b"\x51" * 32
    _add_skip(tmp_catalog, drive, scan, "Backup/Windows/a.dll", keep_dir_h, "os")
    _add_skip(tmp_catalog, drive, scan, "Backup/Secret/wallet.dat", sensitive_h, "os")
    tmp_catalog.execute("UPDATE objects SET sensitive=1 WHERE hash=?", (sensitive_h,))
    tmp_catalog.commit()

    rows = manifest.proposed_skips(tmp_catalog, drive)
    paths = {r.path for r in rows}
    assert "Backup/Windows/a.dll" in paths
    assert "Backup/Secret/wallet.dat" not in paths  # sensitive filtered in SQL

    path = manifest.write_manifest_file(tmp_catalog, drive, "d1")
    text = path.read_text(encoding="utf-8")
    assert "Backup/Secret" not in text
    assert "Backup/Windows" in text


def test_manifest_excludes_time_machine_member(tmp_catalog: sqlite3.Connection) -> None:
    drive, scan = _seed_drive(tmp_catalog)
    tid = tmp_catalog.execute(
        "INSERT INTO tree_instances (drive_id, root_path, kind, tree_hash, member_count, "
        "total_bytes) VALUES (?,?,?,?,?,?)",
        (drive, "Backup/TM", "backup:time-machine", b"\x00" * 32, 1, 10),
    ).lastrowid
    tmp_catalog.commit()
    tm_h = b"\x52" * 32
    _add_skip(tmp_catalog, drive, scan, "Backup/TM/x.dll", tm_h, "os", tree_instance_id=tid)
    rows = manifest.proposed_skips(tmp_catalog, drive)
    assert all("Backup/TM" not in r.path for r in rows)


# ── helpers ─────────────────────────────────────────────────────────────────────
def _seed_drive(conn: sqlite3.Connection, slug: str = "d1") -> tuple[int, int]:
    dev = conn.execute(
        "INSERT INTO devices (slug, physical_desc, created_at, updated_at) VALUES (?,?,?,?)",
        (slug + "-dev", "desc", _NOW, _NOW),
    ).lastrowid
    drive = conn.execute(
        "INSERT INTO drives (device_id, slug, media_kind, mount_point, attached_at, "
        "free_bytes, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
        (dev, slug, "flash", "/Volumes/" + slug, _NOW, 1, _NOW, _NOW),
    ).lastrowid
    scan = conn.execute(
        "INSERT INTO scans (drive_id, started_at, status, tool_version) VALUES (?,?,?,?)",
        (drive, _NOW, "complete", "0.1"),
    ).lastrowid
    conn.commit()
    return drive, scan


def _add_skip(
    conn: sqlite3.Connection,
    drive: int,
    scan: int,
    path: str,
    h: bytes,
    reason: str,
    *,
    size: int = 10,
    tree_instance_id: int | None = None,
) -> None:
    """Add a file + object + a proposed Tier-1 skip:<reason> disposition row."""
    conn.execute(
        "INSERT INTO files (drive_id, first_scan_id, scan_id, path, size, mtime, hash, "
        "tree_instance_id) VALUES (?,?,?,?,?,?,?,?)",
        (drive, scan, scan, path, size, _NOW, h, tree_instance_id),
    )
    conn.execute(
        "INSERT OR IGNORE INTO objects (hash, size, state) VALUES (?,?, 'pending')",
        (h, size),
    )
    conn.execute(
        "INSERT OR IGNORE INTO classifications "
        "(hash, stage, tier, source, category, status, created_at) "
        "VALUES (?, 'disposition', 'rule', ?, ?, 'proposed', ?)",
        (h, "rule:" + reason, "skip:" + reason, _NOW),
    )
    conn.commit()


def _distinct_skip_dirs(conn: sqlite3.Connection, drive: int) -> int:
    rows = manifest.proposed_skips(conn, drive)
    dirs = set()
    for r in rows:
        parent = r.path.rsplit("/", 1)[0] if "/" in r.path else ""
        dirs.add(parent)
    return len(dirs)
