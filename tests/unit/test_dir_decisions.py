"""Unit tests for the Gate-1 dir_decisions ledger + cascade resolver (Plan 02-10).

Covers Task 1's contract (D2-18, §8.6.1, FR-C9):
  * migration 003 brings a fresh catalog to schema v3 with the CHECK-constrained
    ``dir_decisions`` table + lookup index;
  * ``resolve_verdict`` is pure, most-specific-path-wins on POSIX components, with
    child-override (a longer-prefix reject-keep beats a parent approve-skip);
  * ``record_decision`` supersedes any prior active verdict → exactly one active
    row per (drive_id, dir);
  * ``materialize_skips`` writes ``approved`` ``skip:<reason>`` classification rows
    for skip-resolved objects and NEVER a skip row for a sensitive/TM object even
    inside an approve-skip directory (D2-04 absolute override).
"""

from __future__ import annotations

import sqlite3

from diskarchiver.catalog import migrations
from diskarchiver.disposition import decisions

_NOW = "2026-07-07T00:00:00Z"


# ── migration 003 ──────────────────────────────────────────────────────────────
def test_migration_brings_catalog_to_current_version(tmp_catalog: sqlite3.Connection) -> None:
    # A fresh catalog runs the whole forward-only ladder, so it reaches the tool's
    # current SCHEMA_VERSION. The dir_decisions migration (003) is part of that
    # ladder (asserted structurally by the table/index test below); later
    # migrations (e.g. 004 files.excluded_reason) advance the version further.
    (version,) = tmp_catalog.execute("PRAGMA user_version").fetchone()
    assert version == migrations.SCHEMA_VERSION
    assert migrations.SCHEMA_VERSION >= 3


def test_dir_decisions_table_and_index_exist(tmp_catalog: sqlite3.Connection) -> None:
    row = tmp_catalog.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='dir_decisions'"
    ).fetchone()
    assert row is not None
    idx = tmp_catalog.execute(
        "SELECT name FROM sqlite_master WHERE type='index' AND name='idx_dir_decisions_lookup'"
    ).fetchone()
    assert idx is not None


def test_verdict_check_constraint_rejects_bad_value(tmp_catalog: sqlite3.Connection) -> None:
    drive, _scan = _seed_drive(tmp_catalog)
    try:
        tmp_catalog.execute(
            "INSERT INTO dir_decisions (drive_id, dir, verdict, source, created_at) "
            "VALUES (?,?,?,?,?)",
            (drive, "X", "bogus-verdict", "manual", _NOW),
        )
        raised = False
    except sqlite3.IntegrityError:
        raised = True
    assert raised, "CHECK constraint should reject an unknown verdict"


# ── resolve_verdict (pure) ──────────────────────────────────────────────────────
def test_resolve_verdict_none_when_no_prefix() -> None:
    decs = [("Backup", "approve-skip")]
    assert decisions.resolve_verdict(decs, "Downloads/2019") is None


def test_resolve_verdict_cascades_to_subtree() -> None:
    decs = [("Backup", "approve-skip")]
    assert decisions.resolve_verdict(decs, "Backup/Windows") == "approve-skip"
    assert decisions.resolve_verdict(decs, "Backup") == "approve-skip"


def test_resolve_verdict_child_override_wins() -> None:
    decs = [("Backup", "approve-skip"), ("Backup/Docs", "reject-keep")]
    # A path under the more-specific reject-keep child keeps.
    assert decisions.resolve_verdict(decs, "Backup/Docs/2008") == "reject-keep"
    # A sibling still under the parent approve-skip skips.
    assert decisions.resolve_verdict(decs, "Backup/Windows") == "approve-skip"


def test_resolve_verdict_component_prefix_not_string_prefix() -> None:
    # 'Backup/Doc' must NOT be treated as a prefix of 'Backup/Documents'.
    decs = [("Backup/Doc", "approve-skip")]
    assert decisions.resolve_verdict(decs, "Backup/Documents") is None


# ── record_decision (one active row per node) ───────────────────────────────────
def test_record_decision_one_active_row_after_redecide(tmp_catalog: sqlite3.Connection) -> None:
    drive, _scan = _seed_drive(tmp_catalog)
    decisions.record_decision(
        tmp_catalog, drive, "Backup", "approve-skip", "os", "manual", "rule:os:backup-tree"
    )
    decisions.record_decision(
        tmp_catalog, drive, "Backup", "reject-keep", None, "manual", None
    )
    tmp_catalog.commit()
    (active,) = tmp_catalog.execute(
        "SELECT COUNT(*) FROM dir_decisions "
        "WHERE drive_id=? AND dir='Backup' AND status='approved'",
        (drive,),
    ).fetchone()
    assert active == 1
    (verdict,) = tmp_catalog.execute(
        "SELECT verdict FROM dir_decisions "
        "WHERE drive_id=? AND dir='Backup' AND status='approved'",
        (drive,),
    ).fetchone()
    assert verdict == "reject-keep"


# ── materialize_skips (keep-dominance + D2-04 override) ─────────────────────────
def test_materialize_writes_approved_skip_rows(tmp_catalog: sqlite3.Connection) -> None:
    drive, scan = _seed_drive(tmp_catalog)
    skipped = b"\x30" * 32
    _add(tmp_catalog, drive, scan, "Backup/Windows/System32/a.dll", skipped)
    decisions.record_decision(
        tmp_catalog, drive, "Backup", "approve-skip", "os", "manual", "rule:os:backup-tree"
    )
    objs, _bytes = decisions.materialize_skips(tmp_catalog, drive)
    tmp_catalog.commit()
    assert objs == 1
    row = tmp_catalog.execute(
        "SELECT category, status, tier FROM classifications "
        "WHERE hash=? AND stage='disposition' AND status='approved'",
        (skipped,),
    ).fetchone()
    assert row is not None
    assert row[0] == "skip:os"
    assert row[1] == "approved"
    assert row[2] == "manual"


def test_materialize_child_override_keeps_child(tmp_catalog: sqlite3.Connection) -> None:
    drive, scan = _seed_drive(tmp_catalog)
    win = b"\x31" * 32
    doc = b"\x32" * 32
    _add(tmp_catalog, drive, scan, "Backup/Windows/x.dll", win)
    _add(tmp_catalog, drive, scan, "Backup/Docs/y.txt", doc)
    decisions.record_decision(
        tmp_catalog, drive, "Backup", "approve-skip", "os", "manual", "rule:os:backup-tree"
    )
    decisions.record_decision(
        tmp_catalog, drive, "Backup/Docs", "reject-keep", None, "manual", None
    )
    decisions.materialize_skips(tmp_catalog, drive)
    tmp_catalog.commit()
    # Windows child skipped; Docs child kept (no approved skip row).
    assert _has_approved_skip(tmp_catalog, win)
    assert not _has_approved_skip(tmp_catalog, doc)


def test_materialize_never_skips_sensitive(tmp_catalog: sqlite3.Connection) -> None:
    drive, scan = _seed_drive(tmp_catalog)
    wallet = b"\x33" * 32
    _add(tmp_catalog, drive, scan, "Backup/Windows/wallet.dat", wallet)
    tmp_catalog.execute("UPDATE objects SET sensitive=1 WHERE hash=?", (wallet,))
    tmp_catalog.commit()
    decisions.record_decision(
        tmp_catalog, drive, "Backup", "approve-skip", "os", "manual", "rule:os:backup-tree"
    )
    objs, _bytes = decisions.materialize_skips(tmp_catalog, drive)
    tmp_catalog.commit()
    assert objs == 0
    assert not _has_approved_skip(tmp_catalog, wallet)


def test_materialize_never_skips_time_machine_member(tmp_catalog: sqlite3.Connection) -> None:
    drive, scan = _seed_drive(tmp_catalog)
    tid = tmp_catalog.execute(
        "INSERT INTO tree_instances (drive_id, root_path, kind, tree_hash, member_count, "
        "total_bytes) VALUES (?,?,?,?,?,?)",
        (drive, "Backup", "backup:time-machine", b"\x00" * 32, 1, 10),
    ).lastrowid
    tmp_catalog.commit()
    tm = b"\x34" * 32
    _add(tmp_catalog, drive, scan, "Backup/Windows/tm.dll", tm, tree_instance_id=tid)
    decisions.record_decision(
        tmp_catalog, drive, "Backup", "approve-skip", "os", "manual", "rule:os:backup-tree"
    )
    objs, _bytes = decisions.materialize_skips(tmp_catalog, drive)
    tmp_catalog.commit()
    assert objs == 0
    assert not _has_approved_skip(tmp_catalog, tm)


def test_materialize_defer_writes_no_skip(tmp_catalog: sqlite3.Connection) -> None:
    drive, scan = _seed_drive(tmp_catalog)
    h = b"\x35" * 32
    _add(tmp_catalog, drive, scan, "Backup/Windows/x.dll", h)
    decisions.record_decision(
        tmp_catalog, drive, "Backup", "defer", "os", "manual", "rule:os:backup-tree"
    )
    objs, _bytes = decisions.materialize_skips(tmp_catalog, drive)
    tmp_catalog.commit()
    assert objs == 0
    assert not _has_approved_skip(tmp_catalog, h)


def test_materialize_reject_supersedes_prior_skip(tmp_catalog: sqlite3.Connection) -> None:
    drive, scan = _seed_drive(tmp_catalog)
    h = b"\x36" * 32
    _add(tmp_catalog, drive, scan, "Backup/Windows/x.dll", h)
    decisions.record_decision(
        tmp_catalog, drive, "Backup", "approve-skip", "os", "manual", "rule:os:backup-tree"
    )
    decisions.materialize_skips(tmp_catalog, drive)
    tmp_catalog.commit()
    assert _has_approved_skip(tmp_catalog, h)
    # Now reject the parent → the object is kept; prior approved skip must supersede.
    decisions.record_decision(
        tmp_catalog, drive, "Backup", "reject-keep", None, "manual", None
    )
    decisions.materialize_skips(tmp_catalog, drive)
    tmp_catalog.commit()
    assert not _has_approved_skip(tmp_catalog, h)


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


def _add(
    conn: sqlite3.Connection,
    drive: int,
    scan: int,
    path: str,
    h: bytes,
    *,
    size: int = 10,
    tree_instance_id: int | None = None,
) -> None:
    conn.execute(
        "INSERT INTO files (drive_id, first_scan_id, scan_id, path, size, mtime, hash, "
        "tree_instance_id) VALUES (?,?,?,?,?,?,?,?)",
        (drive, scan, scan, path, size, _NOW, h, tree_instance_id),
    )
    conn.execute(
        "INSERT OR IGNORE INTO objects (hash, size, state) VALUES (?,?, 'pending')",
        (h, size),
    )
    conn.commit()


def _has_approved_skip(conn: sqlite3.Connection, h: bytes) -> bool:
    row = conn.execute(
        "SELECT 1 FROM classifications WHERE hash=? AND stage='disposition' "
        "AND category LIKE 'skip:%' AND status='approved'",
        (h,),
    ).fetchone()
    return row is not None
    # The tmp_catalog fixture is provided by tests/conftest.py.
