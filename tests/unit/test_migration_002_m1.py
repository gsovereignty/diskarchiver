"""Unit tests for migration 002 — the M1 §10 schema extension.

Proves the four properties the plan's threat model and success criteria demand:
  * SCHEMA_VERSION == 2 and the deferred §10 tables/indexes/views all exist;
  * the migration is EXTEND-only (re-apply preserves seeded M0 rows byte-identically
    and leaves the `files` column set unchanged — R-OQ2, T-02-01);
  * re-applying is an idempotent no-op leaving user_version == 2 (T-02-03);
  * v_unaccounted compiles and returns rows against EMPTY plan_items (Pitfall 7 /
    T-02-02);
  * the retirement-gate and dupes query plans are index-driven, never `SCAN files`
    (NFR-4 / T-02-04).
"""

from __future__ import annotations

import sqlite3

from diskarchiver.catalog import db, migrations

M1_TABLES = {
    "tree_instances",
    "objects",
    "classifications",
    "plans",
    "plan_items",
    "exclusions",
}
M1_INDEXES = {
    "idx_trees_hash",
    "idx_classifications_lookup",
    "idx_plan_items_hash",
    "idx_plan_items_tree",
}
M1_VIEWS = {
    "v_unaccounted",
    "v_object_locations",
    "v_dupes",
    "v_drive_novelty",
    "v_object_earliest_times",
}


def _seed_drive(conn: sqlite3.Connection) -> tuple[int, int]:
    """Insert a device + drive + scan, returning (drive_id, scan_id).

    Mirrors the M0 ``test_catalog._seed_drive`` INSERT shape so the extend-only
    test proves real M0 rows survive a re-apply.
    """
    now = "2026-07-07T00:00:00Z"
    device_id = conn.execute(
        "INSERT INTO devices (slug, physical_desc, created_at, updated_at) VALUES (?,?,?,?)",
        ("d02", "silver LaCie usb", now, now),
    ).lastrowid
    drive_id = conn.execute(
        "INSERT INTO drives (device_id, slug, media_kind, mount_point, attached_at, "
        "free_bytes, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
        (device_id, "d02a", "flash", "/Volumes/TEST2", now, 4321, now, now),
    ).lastrowid
    scan_id = conn.execute(
        "INSERT INTO scans (drive_id, started_at, status, tool_version) VALUES (?,?,?,?)",
        (drive_id, now, "running", "0.1.0"),
    ).lastrowid
    conn.commit()
    return drive_id, scan_id


def _names(conn: sqlite3.Connection, obj_type: str) -> set[str]:
    return {
        r[0]
        for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type=?", (obj_type,)
        ).fetchall()
    }


def test_schema_version_at_least_2(tmp_catalog):
    # Migration 002 landed schema v2; later migrations (003+) only extend further.
    # Assert version-agnostically against the current SCHEMA_VERSION so a new
    # forward-only migration never breaks this M1-tables test (R-OQ2).
    assert migrations.SCHEMA_VERSION >= 2
    (version,) = tmp_catalog.execute("PRAGMA user_version").fetchone()
    assert version == migrations.SCHEMA_VERSION


def test_m1_tables_indexes_views_exist(tmp_catalog):
    assert M1_TABLES <= _names(tmp_catalog, "table")
    assert M1_INDEXES <= _names(tmp_catalog, "index")
    assert M1_VIEWS <= _names(tmp_catalog, "view")
    # tree_instances.incomplete: NOT NULL DEFAULT 0 (RESEARCH Pattern 4 / Q-29).
    cols = {
        r[1]: (r[3], r[4])  # name -> (notnull, dflt_value)
        for r in tmp_catalog.execute("PRAGMA table_info(tree_instances)").fetchall()
    }
    assert "incomplete" in cols
    notnull, dflt = cols["incomplete"]
    assert notnull == 1
    assert str(dflt) == "0"
    # Each view is queryable without error.
    for view in M1_VIEWS:
        tmp_catalog.execute(f"SELECT * FROM {view} LIMIT 1").fetchall()


def test_extend_not_migrate_preserves_m0_rows(tmp_path):
    """Seeded M0 rows and the files column set survive a re-apply (R-OQ2, T-02-01)."""
    conn = db.connect(str(tmp_path / "catalog.sqlite"))
    migrations.apply(conn)
    drive_id, scan_id = _seed_drive(conn)
    file_hash = b"\x07" * 32
    conn.execute(
        "INSERT INTO files (drive_id, first_scan_id, scan_id, path, size, mtime, hash) "
        "VALUES (?,?,?,?,?,?,?)",
        (drive_id, scan_id, scan_id, "docs/keep.txt", 42, "2020-01-01T00:00:00Z", file_hash),
    )
    conn.commit()
    before = conn.execute(
        "SELECT id, drive_id, scan_id, path, size, mtime, hash FROM files"
    ).fetchall()
    files_cols_before = [tuple(r) for r in conn.execute("PRAGMA table_info(files)").fetchall()]

    # Re-apply: must be a no-op that touches nothing.
    result = migrations.apply(conn)
    assert result == migrations.SCHEMA_VERSION
    (version,) = conn.execute("PRAGMA user_version").fetchone()
    assert version == migrations.SCHEMA_VERSION

    after = conn.execute(
        "SELECT id, drive_id, scan_id, path, size, mtime, hash FROM files"
    ).fetchall()
    files_cols_after = [tuple(r) for r in conn.execute("PRAGMA table_info(files)").fetchall()]
    assert after == before  # byte-identical row survival
    assert files_cols_after == files_cols_before  # files table not rebuilt
    conn.close()


def test_apply_is_idempotent(tmp_path):
    """A second apply on the same connection raises nothing and stays put (T-02-03)."""
    conn = db.connect(str(tmp_path / "catalog.sqlite"))
    assert migrations.apply(conn) == migrations.SCHEMA_VERSION
    # IF NOT EXISTS guards make re-run safe.
    assert migrations.apply(conn) == migrations.SCHEMA_VERSION
    (version,) = conn.execute("PRAGMA user_version").fetchone()
    assert version == migrations.SCHEMA_VERSION
    conn.close()


def test_v_unaccounted_compiles_with_empty_plan_items(tmp_path):
    """A file under a COMPLETE scan is unaccounted pre-M3 — no 'no such table' (T-02-02)."""
    conn = db.connect(str(tmp_path / "catalog.sqlite"))
    migrations.apply(conn)
    drive_id, scan_id = _seed_drive(conn)
    conn.execute(
        "UPDATE scans SET status='complete', finished_at=? WHERE id=?",
        ("2026-07-07T01:00:00Z", scan_id),
    )
    conn.execute(
        "INSERT INTO files (drive_id, first_scan_id, scan_id, path, size, hash) "
        "VALUES (?,?,?,?,?,?)",
        (drive_id, scan_id, scan_id, "docs/orphan.txt", 10, b"\x09" * 32),
    )
    conn.commit()
    # No classifications / plan_items / exclusions rows exist: the "verified in
    # archive" branch never matches (empty plan_items), which is correct pre-M3, so
    # the file surfaces as unaccounted.
    rows = conn.execute(
        "SELECT drive_id, path FROM v_unaccounted WHERE drive_id=?", (drive_id,)
    ).fetchall()
    assert (drive_id, "docs/orphan.txt") in [(r[0], r[1]) for r in rows]
    conn.close()


def test_view_query_plans_use_index(tmp_path):
    """Retirement-gate & dupes branches resolve by index, never SCAN files (NFR-4)."""
    conn = db.connect(str(tmp_path / "catalog.sqlite"))
    migrations.apply(conn)

    def plan_text(sql: str, params: tuple = ()) -> str:
        rows = conn.execute("EXPLAIN QUERY PLAN " + sql, params).fetchall()
        return " ".join(str(r[-1]) for r in rows)

    # (1) dupes GROUP BY over files — must stream off the covering idx_files_hash.
    dupes = plan_text(
        "SELECT f.hash, f.size, COUNT(DISTINCT f.drive_id) AS dc "
        "FROM files f WHERE f.hash IS NOT NULL "
        "GROUP BY f.hash HAVING COUNT(DISTINCT f.drive_id) > 1"
    )
    assert "USING INDEX" in dupes or "USING COVERING INDEX" in dupes
    assert "SCAN files" not in dupes and "SCAN f " not in (dupes + " ")

    # (2) v_unaccounted approved-skip branch — idx_classifications_lookup.
    cls = plan_text(
        "SELECT 1 FROM classifications c WHERE c.hash=? AND c.stage='disposition' "
        "AND c.category LIKE 'skip:%' AND c.status='approved'",
        (b"\x01" * 32,),
    )
    assert "USING INDEX" in cls or "USING COVERING INDEX" in cls
    assert "SCAN files" not in cls

    # (3) v_unaccounted verified-in-archive branch — idx_plan_items_hash/_tree via OR.
    items = plan_text(
        "SELECT 1 FROM plan_items pi WHERE pi.status='verified' "
        "AND (pi.hash=? OR pi.tree_instance_id=?)",
        (b"\x01" * 32, 1),
    )
    assert "USING INDEX" in items or "USING COVERING INDEX" in items
    assert "SCAN files" not in items
    conn.close()
