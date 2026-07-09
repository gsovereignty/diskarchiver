"""Unit tests for the Tier-1 selection rules (Plan 02-04, FR-C9).

Task 2 covers the pure surface: the exact v1 reason vocabulary, the ``skip()``
guard (no un-vocabularied category can reach the catalog, T-02-04-05), the
deterministic ``reason_precedence``, and the directory-granularity classifier
(``classify_directory``) — default-keep on ambiguity (D2-03), skip:empty for
empty dirs, and never skip:junk at directory level (junk is file-level, D2-05).

Task 3 covers keep-dominance object-verdict composition through the single
writer, with the sensitive (D2-04) and Time Machine (D2-04) force-keep overrides.
"""

from __future__ import annotations

import sqlite3

import pytest

from diskarchiver import config
from diskarchiver.catalog.writer import CatalogWriter
from diskarchiver.llm.schema import schema_for
from diskarchiver.selection import rules


@pytest.fixture
def rulepack() -> dict:
    return config.load_rule_pack("junk").sections


# ── vocabulary + skip() guard ──────────────────────────────────────────────────
def test_vocab_is_exact_spec_v1_set() -> None:
    assert rules.SKIP_REASONS == frozenset(
        {"os", "application", "cache", "installer", "junk", "empty"}
    )
    assert rules.KEEP == "keep"


def test_skip_builds_prefixed_reason() -> None:
    assert rules.skip("os") == "skip:os"
    assert rules.skip("junk") == "skip:junk"


def test_skip_rejects_unvocabularied_reason() -> None:
    with pytest.raises(ValueError):
        rules.skip("bogus")


def test_reason_precedence_is_deterministic() -> None:
    assert rules.reason_precedence({"junk", "os"}) == "os"
    assert rules.reason_precedence({"empty", "cache"}) == "cache"
    assert rules.reason_precedence({"junk", "empty"}) == "junk"
    assert rules.reason_precedence({"cache"}) == "cache"


# ── classify_directory (directory-granularity, D2-01/03) ───────────────────────
def test_empty_directory_is_skip_empty(rulepack: dict) -> None:
    v = rules.classify_directory("some/dir", [], is_in_backup_tree=False, rulepack=rulepack)
    assert v.verdict == "skip:empty"
    assert v.reason == "empty"


def test_directory_with_only_junk_is_skip_empty(rulepack: dict) -> None:
    v = rules.classify_directory(
        "some/dir", [".DS_Store", "Thumbs.db"], is_in_backup_tree=False, rulepack=rulepack
    )
    assert v.verdict == "skip:empty"


def test_unmatched_directory_defaults_to_keep(rulepack: dict) -> None:
    v = rules.classify_directory(
        "My Documents/2008", ["a.jpg", "b.jpg"], is_in_backup_tree=False, rulepack=rulepack
    )
    assert v.verdict == rules.KEEP
    assert v.reason is None


def test_backup_tree_windows_skip_os_peer_documents_keep(rulepack: dict) -> None:
    win = rules.classify_directory(
        "Windows/System32", ["k.dll"], is_in_backup_tree=True, rulepack=rulepack
    )
    assert win.verdict == "skip:os"
    docs = rules.classify_directory(
        "Users/bob/Documents", ["cv.pdf"], is_in_backup_tree=True, rulepack=rulepack
    )
    assert docs.verdict == rules.KEEP


def test_classify_directory_never_returns_skip_junk(rulepack: dict) -> None:
    # A dir with junk + a real file → keep (junk is file-level, applied in Task 3).
    v = rules.classify_directory(
        "d", [".DS_Store", "real.txt"], is_in_backup_tree=False, rulepack=rulepack
    )
    assert v.verdict == rules.KEEP
    # All-junk dir → skip:empty, NOT skip:junk.
    alljunk = rules.classify_directory(
        "d", [".DS_Store"], is_in_backup_tree=False, rulepack=rulepack
    )
    assert alljunk.verdict != "skip:junk"


# ── Task 3: keep-dominance composition + overrides (needs the catalog) ─────────
_NOW = "2026-01-01T00:00:00Z"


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


def _backup_markers(conn: sqlite3.Connection, drive: int, scan: int) -> None:
    """Give the drive a >=2-marker Windows backup tree rooted at 'Backup/'."""
    _add(conn, drive, scan, "Backup/Windows/System32/k.dll", b"\x01" * 32)
    _add(conn, drive, scan, "Backup/Program Files/app.exe", b"\x02" * 32)
    _add(conn, drive, scan, "Backup/ProgramData/d.bin", b"\x03" * 32)


def _compose(conn: sqlite3.Connection, drive: int, rp: dict) -> int:
    w = CatalogWriter(conn)
    w.start()
    n = rules.compose_object_selections(conn, w, drive, rp)
    w.close()
    conn.commit()
    return n


def _disp(conn: sqlite3.Connection, h: bytes) -> tuple[str, str]:
    row = conn.execute(
        "SELECT category, source FROM classifications "
        "WHERE hash=? AND stage='disposition' AND tier='rule'",
        (h,),
    ).fetchone()
    assert row is not None, "no selection row for object"
    return row[0], row[1]


def test_keep_dominance_one_keep_sighting_wins(tmp_catalog, rulepack) -> None:
    drive, scan = _seed_drive(tmp_catalog)
    _backup_markers(tmp_catalog, drive, scan)
    shared = b"\x10" * 32
    _add(tmp_catalog, drive, scan, "Backup/Windows/System32/shared.dll", shared)  # skip:os
    _add(tmp_catalog, drive, scan, "My Docs/shared.dll", shared)  # keep
    _compose(tmp_catalog, drive, rulepack)
    category, _ = _disp(tmp_catalog, shared)
    assert category == "keep"


def test_all_sightings_skipped_is_skip(tmp_catalog, rulepack) -> None:
    drive, scan = _seed_drive(tmp_catalog)
    _backup_markers(tmp_catalog, drive, scan)
    only = b"\x11" * 32
    _add(tmp_catalog, drive, scan, "Backup/Windows/System32/only.dll", only)  # skip:os
    _compose(tmp_catalog, drive, rulepack)
    category, source = _disp(tmp_catalog, only)
    assert category == "skip:os"
    assert source.startswith("rule:os")


def test_junk_is_invisible_file_level_skip_junk(tmp_catalog, rulepack) -> None:
    drive, scan = _seed_drive(tmp_catalog)
    dsstore = b"\x12" * 32
    _add(tmp_catalog, drive, scan, "somedir/.DS_Store", dsstore)
    _compose(tmp_catalog, drive, rulepack)
    category, source = _disp(tmp_catalog, dsstore)
    assert category == "skip:junk"
    assert source.startswith("rule:junk")  # 02-10 hides rule:junk* from the manifest
    # Still catalogued for completeness (G1): the object row survives.
    (present,) = tmp_catalog.execute(
        "SELECT COUNT(*) FROM objects WHERE hash=?", (dsstore,)
    ).fetchone()
    assert present == 1


def test_junk_in_kept_dir_keep_dominates_if_also_nonjunk(tmp_catalog, rulepack) -> None:
    drive, scan = _seed_drive(tmp_catalog)
    h = b"\x13" * 32
    _add(tmp_catalog, drive, scan, "docs/.DS_Store", h)  # skip:junk sighting
    _add(tmp_catalog, drive, scan, "docs/real.txt", h)  # keep sighting
    _compose(tmp_catalog, drive, rulepack)
    category, _ = _disp(tmp_catalog, h)
    assert category == "keep"


def test_sensitive_override_forces_keep(tmp_catalog, rulepack) -> None:
    drive, scan = _seed_drive(tmp_catalog)
    _backup_markers(tmp_catalog, drive, scan)
    wallet = b"\x14" * 32
    _add(tmp_catalog, drive, scan, "Backup/Windows/System32/wallet.dll", wallet)  # skip:os
    tmp_catalog.execute("UPDATE objects SET sensitive=1 WHERE hash=?", (wallet,))
    tmp_catalog.commit()
    _compose(tmp_catalog, drive, rulepack)
    category, _ = _disp(tmp_catalog, wallet)
    assert category == "keep"  # D2-04 sensitive rescue fires against all-skip


def test_time_machine_member_override_forces_keep(tmp_catalog, rulepack) -> None:
    drive, scan = _seed_drive(tmp_catalog)
    _backup_markers(tmp_catalog, drive, scan)
    tid = tmp_catalog.execute(
        "INSERT INTO tree_instances (drive_id, root_path, kind, tree_hash, member_count, "
        "total_bytes) VALUES (?,?,?,?,?,?)",
        (drive, "Backup", "backup:time-machine", b"\x00" * 32, 1, 10),
    ).lastrowid
    tmp_catalog.commit()
    tm = b"\x15" * 32
    _add(
        tmp_catalog, drive, scan, "Backup/Windows/System32/tm.dll", tm, tree_instance_id=tid
    )  # skip:os but a TM member
    _compose(tmp_catalog, drive, rulepack)
    category, _ = _disp(tmp_catalog, tm)
    assert category == "keep"  # D2-04 Time Machine rescue fires


def test_compose_is_idempotent(tmp_catalog, rulepack) -> None:
    drive, scan = _seed_drive(tmp_catalog)
    h = b"\x16" * 32
    _add(tmp_catalog, drive, scan, "docs/a.txt", h)
    _compose(tmp_catalog, drive, rulepack)
    _compose(tmp_catalog, drive, rulepack)  # re-run
    (count,) = tmp_catalog.execute(
        "SELECT COUNT(*) FROM classifications "
        "WHERE hash=? AND stage='disposition' AND tier='rule'",
        (h,),
    ).fetchone()
    assert count == 1


def test_every_object_gets_exactly_one_selection_row(tmp_catalog, rulepack) -> None:
    drive, scan = _seed_drive(tmp_catalog)
    _backup_markers(tmp_catalog, drive, scan)
    _add(tmp_catalog, drive, scan, "docs/keep.txt", b"\x20" * 32)
    _add(tmp_catalog, drive, scan, "photos/pic.jpg", b"\x21" * 32)
    n = _compose(tmp_catalog, drive, rulepack)
    (distinct,) = tmp_catalog.execute(
        "SELECT COUNT(DISTINCT hash) FROM files WHERE drive_id=? AND hash IS NOT NULL",
        (drive,),
    ).fetchone()
    (rows,) = tmp_catalog.execute(
        "SELECT COUNT(*) FROM classifications WHERE stage='disposition' AND tier='rule'"
    ).fetchone()
    assert n == distinct
    assert rows == distinct  # exactly one row per object, all covered (SC1)


def test_compose_large_flat_directory_is_linear(tmp_catalog, rulepack) -> None:
    """Perf guard: a directory with thousands of files composes in well under a
    second. The directory verdict (classify_directory) is memoized per directory,
    so cost is O(files), not O(files²). Pre-fix this path took minutes of CPU on the
    ADATA corpus's ~20k-file directories (killed at 44 min). Regression = O(n²) back.
    """
    import time

    drive, scan = _seed_drive(tmp_catalog)
    n_files = 3000
    files_rows = []
    objects_rows = []
    for i in range(n_files):
        h = i.to_bytes(4, "big") + b"\x00" * 28  # distinct object per file
        files_rows.append((drive, scan, scan, f"Photos/2014/IMG_{i:05d}.jpg", 10, _NOW, h, None))
        objects_rows.append((h, 10))
    tmp_catalog.executemany(
        "INSERT INTO files (drive_id, first_scan_id, scan_id, path, size, mtime, hash, "
        "tree_instance_id) VALUES (?,?,?,?,?,?,?,?)",
        files_rows,
    )
    tmp_catalog.executemany(
        "INSERT OR IGNORE INTO objects (hash, size, state) VALUES (?,?, 'pending')",
        objects_rows,
    )
    tmp_catalog.commit()

    start = time.perf_counter()
    n = _compose(tmp_catalog, drive, rulepack)
    elapsed = time.perf_counter() - start

    assert n == n_files, f"expected {n_files} objects classified, got {n}"
    assert elapsed < 2.0, (
        f"compose of {n_files} files took {elapsed:.2f}s — O(n²) regression? "
        "(post-fix this is milliseconds; pre-fix ~20k-file dirs took minutes)"
    )
    # These are user photos with no junk/backup markers → all keep (D2-03).
    cat, _ = _disp(tmp_catalog, (0).to_bytes(4, "big") + b"\x00" * 28)
    assert cat == "keep"


# ── quick-260709-k2o: the two SANCTIONED byte strings stay "disposition" ───────
# The concept was renamed disposition→selection, but two on-disk/on-wire tokens
# MUST remain the literal "disposition" for FR-C5 idempotency (no supersede, no
# re-run against the live catalog). These are positive proofs, not just WHERE
# clauses, so a future accidental rename fails loudly here.
def test_stored_stage_token_is_still_disposition(tmp_catalog, rulepack) -> None:
    """A composed rule verdict persists ``stage`` as the byte string "disposition"."""
    drive, scan = _seed_drive(tmp_catalog)
    h = b"\x55" * 32
    _add(tmp_catalog, drive, scan, "docs/keep.txt", h)  # a plain keep object
    _compose(tmp_catalog, drive, rulepack)
    row = tmp_catalog.execute(
        "SELECT stage FROM classifications WHERE hash=? AND tier='rule'", (h,)
    ).fetchone()
    assert row is not None
    stage = row[0]
    assert stage == "disposition"  # sanctioned stored token — MUST NOT change


def test_fr_c4_wire_field_name_is_still_disposition() -> None:
    """The FR-C4 selection-stage output schema still emits a field named "disposition"."""
    assert any(f.name == "disposition" for f in schema_for("disposition"))
