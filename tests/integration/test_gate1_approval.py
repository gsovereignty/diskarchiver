"""Integration tests for the Gate-1 approve / reject / defer commands (Plan 02-10).

End-to-end proof of Task 3's contract (D2-18, §8.6.1, FR-C9, FR-R4):
  * ``approve <slug>:<dir>`` materializes ``approved`` skip classification rows for
    objects under the node and writes exactly one ``disposition-approve`` event
    (events row count == JSONL line count — FR-R4 dual-write);
  * approve-parent then reject-child leaves the child subtree with NO active
    approved-skip row (child-override cascade proven end-to-end, D2-18);
  * ``approve --defer`` writes zero approved-skip classifications + a
    ``disposition-defer`` event;
  * unknown slug → clean ClickException; approving a sensitive-only directory
    writes zero skip rows (D2-04);
  * the ``classifications`` rows written are exactly what ``v_unaccounted`` counts
    as approved-skip (branch b): an approved object drops out, a deferred one does
    not (FR-V3 retirement proof).
"""

from __future__ import annotations

import json
import os
import sqlite3

import click
import pytest

from diskarchiver.catalog import db, migrations
from diskarchiver.commands import approve as approve_cmd
from diskarchiver.commands import reject as reject_cmd

_NOW = "2026-07-07T00:00:00Z"


def _make_catalog(tmp_path) -> tuple[str, str]:
    """Write a config TOML + create a migrated catalog; return (config_path, catalog_path)."""
    catalog_path = tmp_path / "catalog.sqlite"
    config_path = tmp_path / "diskarchiver.toml"
    config_path.write_text(f'catalog_path = "{catalog_path.as_posix()}"\n')
    conn = db.connect(os.fspath(catalog_path))
    migrations.apply(conn)
    conn.close()
    return os.fspath(config_path), os.fspath(catalog_path)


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
    reason: str = "os",
    *,
    size: int = 10,
) -> None:
    conn.execute(
        "INSERT INTO files (drive_id, first_scan_id, scan_id, path, size, mtime, hash) "
        "VALUES (?,?,?,?,?,?,?)",
        (drive, scan, scan, path, size, _NOW, h),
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


def _approved_skip(conn: sqlite3.Connection, h: bytes) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM classifications WHERE hash=? AND stage='disposition' "
            "AND category LIKE 'skip:%' AND status='approved'",
            (h,),
        ).fetchone()
        is not None
    )


def _in_unaccounted(conn: sqlite3.Connection, h: bytes) -> bool:
    return (
        conn.execute("SELECT 1 FROM v_unaccounted WHERE hash=?", (h,)).fetchone() is not None
    )


# ── tests ────────────────────────────────────────────────────────────────────────
def test_approve_materializes_and_emits_single_event(tmp_path) -> None:
    config_path, catalog_path = _make_catalog(tmp_path)
    conn = db.connect(catalog_path)
    drive, scan = _seed_drive(conn)
    h = b"\x60" * 32
    _add_skip(conn, drive, scan, "Backup/Windows/a.dll", h)
    conn.close()

    lines = approve_cmd.run(config_path, "d1:Backup")
    assert lines  # operator summary

    conn = db.connect(catalog_path)
    assert _approved_skip(conn, h)
    (n_events,) = conn.execute(
        "SELECT COUNT(*) FROM events WHERE kind='disposition-approve' AND subject='d1'"
    ).fetchone()
    assert n_events == 1
    # Dual-write: events row count == JSONL line count (FR-R4).
    jsonl = tmp_path / "catalog.events.jsonl"
    approve_lines = [
        ln
        for ln in jsonl.read_text(encoding="utf-8").splitlines()
        if '"disposition-approve"' in ln
    ]
    assert len(approve_lines) == n_events
    conn.close()


def test_approved_object_drops_out_of_unaccounted(tmp_path) -> None:
    config_path, catalog_path = _make_catalog(tmp_path)
    conn = db.connect(catalog_path)
    drive, scan = _seed_drive(conn)
    h = b"\x61" * 32
    _add_skip(conn, drive, scan, "Backup/Windows/a.dll", h)
    assert _in_unaccounted(conn, h)  # before approval it is unaccounted
    conn.close()

    approve_cmd.run(config_path, "d1:Backup")

    conn = db.connect(catalog_path)
    assert not _in_unaccounted(conn, h)  # approved skip removes it (v_unaccounted branch b)
    conn.close()


def test_defer_writes_no_skip_and_stays_unaccounted(tmp_path) -> None:
    config_path, catalog_path = _make_catalog(tmp_path)
    conn = db.connect(catalog_path)
    drive, scan = _seed_drive(conn)
    h = b"\x62" * 32
    _add_skip(conn, drive, scan, "Backup/Windows/a.dll", h)
    conn.close()

    approve_cmd.run(config_path, "d1:Backup", defer=True)

    conn = db.connect(catalog_path)
    assert not _approved_skip(conn, h)  # defer never approves a skip
    assert _in_unaccounted(conn, h)  # deferred object is NOT retirement-safe
    (n_defer,) = conn.execute(
        "SELECT COUNT(*) FROM events WHERE kind='disposition-defer' AND subject='d1'"
    ).fetchone()
    assert n_defer == 1
    conn.close()


def test_reject_child_overrides_parent_approve(tmp_path) -> None:
    config_path, catalog_path = _make_catalog(tmp_path)
    conn = db.connect(catalog_path)
    drive, scan = _seed_drive(conn)
    win = b"\x63" * 32
    doc = b"\x64" * 32
    _add_skip(conn, drive, scan, "Backup/Windows/x.dll", win)
    _add_skip(conn, drive, scan, "Backup/Docs/y.dll", doc)
    conn.close()

    approve_cmd.run(config_path, "d1:Backup")
    reject_cmd.run(config_path, "d1:Backup/Docs")

    conn = db.connect(catalog_path)
    assert _approved_skip(conn, win)  # Windows child still skipped
    assert not _approved_skip(conn, doc)  # Docs child kept (child-override cascade)
    (n_reject,) = conn.execute(
        "SELECT COUNT(*) FROM events WHERE kind='disposition-reject' AND subject='d1'"
    ).fetchone()
    assert n_reject == 1
    conn.close()


def test_sensitive_only_directory_writes_zero_skip(tmp_path) -> None:
    config_path, catalog_path = _make_catalog(tmp_path)
    conn = db.connect(catalog_path)
    drive, scan = _seed_drive(conn)
    wallet = b"\x65" * 32
    # A sensitive object gets NO proposed skip (02-04 force-keeps it); model that by
    # marking it sensitive and giving it no skip classification.
    conn.execute(
        "INSERT INTO files (drive_id, first_scan_id, scan_id, path, size, mtime, hash) "
        "VALUES (?,?,?,?,?,?,?)",
        (drive, scan, scan, "Backup/Secret/wallet.dat", 10, _NOW, wallet),
    )
    conn.execute(
        "INSERT OR IGNORE INTO objects (hash, size, state, sensitive) VALUES (?,?, 'pending', 1)",
        (wallet, 10),
    )
    conn.commit()
    conn.close()

    approve_cmd.run(config_path, "d1:Backup")

    conn = db.connect(catalog_path)
    assert not _approved_skip(conn, wallet)  # sensitive never approved-away (D2-04)
    conn.close()


def test_unknown_slug_raises_clickexception(tmp_path) -> None:
    config_path, _ = _make_catalog(tmp_path)
    with pytest.raises(click.ClickException):
        approve_cmd.run(config_path, "nope:Backup")


def test_approve_all_covers_top_level_groups(tmp_path) -> None:
    config_path, catalog_path = _make_catalog(tmp_path)
    conn = db.connect(catalog_path)
    drive, scan = _seed_drive(conn)
    a = b"\x66" * 32
    b = b"\x67" * 32
    _add_skip(conn, drive, scan, "Backup/Windows/a.dll", a, "os")
    _add_skip(conn, drive, scan, "Cache/tmp/b.tmp", b, "cache")
    conn.close()

    approve_cmd.run(config_path, "d1", approve_all=True)

    conn = db.connect(catalog_path)
    assert _approved_skip(conn, a)
    assert _approved_skip(conn, b)
    # One event per top-level decision group.
    (n_events,) = conn.execute(
        "SELECT COUNT(*) FROM events WHERE kind='disposition-approve' AND subject='d1'"
    ).fetchone()
    assert n_events == 2
    conn.close()


def test_event_detail_is_json_and_carries_dir(tmp_path) -> None:
    config_path, catalog_path = _make_catalog(tmp_path)
    conn = db.connect(catalog_path)
    drive, scan = _seed_drive(conn)
    h = b"\x68" * 32
    _add_skip(conn, drive, scan, "Backup/Windows/a.dll", h)
    conn.close()

    approve_cmd.run(config_path, "d1:Backup")

    conn = db.connect(catalog_path)
    (detail,) = conn.execute(
        "SELECT detail FROM events WHERE kind='disposition-approve' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    parsed = json.loads(detail)
    assert parsed["dir"] == "Backup"
    assert parsed["verdict"] == "approve-skip"
    assert "objects_skipped" in parsed
    conn.close()
