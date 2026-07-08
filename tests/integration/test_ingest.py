"""Integration tests for the ``ingest`` verb (Plan 02-13, FR-I1/I2/I5/D2-13/D2-21).

End-to-end proof of the separate disposition-gated CAS staging pass:
  * ``ingest <slug>`` stages exactly the disposition-keep, pending objects sighted on
    the drive via the 02-09 write-path (``cas.store.stage_object``); skip objects are
    never staged (FR-I2);
  * the reported staged-keep tally equals a direct COUNT over committed
    ``objects.state`` — not an in-memory counter (D2-13);
  * ``drives.status`` advances ``classified``→``ingested`` ONLY when zero keep objects
    remain ``pending``; a forced IntegrityError leaves it ``classified`` (FR-I2);
  * a drive reaching ``ingested`` fires the 02-11 ``snapshot_catalog(...,
    trigger="drive-ingested")``; a drive that stays ``classified`` fires none (D2-21);
  * teed-then-skipped objects are auto-cleaned from the CAS and never counted (D2-13);
  * an already-``staged``/``archived`` object is never re-copied (§11.2.1);
  * destination absent → graceful degrade; ``ingest --pending`` completes deferred
    copies on re-attach (FR-I5); a fully-skipped drive stages zero objects.
"""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import blake3

from diskarchiver.cas import store as cas_store
from diskarchiver.catalog import db, migrations
from diskarchiver.commands import ingest as ingest_cmd
from diskarchiver.scan.pipeline import FILE_UPSERT_SQL

_NOW = "2026-07-07T00:00:00Z"


# ── seeding helpers ───────────────────────────────────────────────────────────
def _digest(content: bytes) -> bytes:
    return blake3.blake3(content).digest()


def _write_config(tmp_path: Path, catalog: Path, destination: Path | str) -> str:
    config = tmp_path / "diskarchiver.toml"
    config.write_text(
        f'catalog_path = "{catalog.as_posix()}"\n'
        f'destination = "{Path(destination).as_posix()}"\n\n'
        f"[pipeline]\nbatch_rows = 1\nbatch_seconds = 0.05\n"
    )
    return os.fspath(config)


def _seed_preflight_pass(catalog: Path, dest: str) -> None:
    conn = sqlite3.connect(os.fspath(catalog))
    try:
        conn.execute(
            "INSERT INTO events (at, actor, kind, subject, detail) VALUES (?,?,?,?,?)",
            (_NOW, "diskarchiver", "preflight-dest", os.path.abspath(dest),
             json.dumps({"verdict": "pass"})),
        )
        conn.commit()
    finally:
        conn.close()


def _seed_drive(conn: sqlite3.Connection, slug: str, mount_point: Path) -> tuple[int, int]:
    dev = conn.execute(
        "INSERT INTO devices (slug, physical_desc, created_at, updated_at) VALUES (?,?,?,?)",
        (slug + "-dev", "desc", _NOW, _NOW),
    ).lastrowid
    drive = conn.execute(
        "INSERT INTO drives (device_id, slug, media_kind, mount_point, attached_at, "
        "status, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
        (dev, slug, "flash", os.fspath(mount_point), _NOW, "classified", _NOW, _NOW),
    ).lastrowid
    scan = conn.execute(
        "INSERT INTO scans (drive_id, started_at, status, tool_version) VALUES (?,?,?,?)",
        (drive, _NOW, "complete", "fixture"),
    ).lastrowid
    conn.commit()
    return int(drive), int(scan)


def _seed_object(
    conn: sqlite3.Connection,
    drive: int,
    scan: int,
    mount_point: Path,
    relpath: str,
    content: bytes,
    *,
    disposition: str,  # 'keep' | 'skip:<reason>' | '' (no classification)
    state: str = "pending",
    on_disk: bytes | None = None,
    stage_now: bool = False,
    staging_root: Path | None = None,
) -> bytes:
    """Seed one object: on-disk source file + files/objects/classifications rows.

    ``on_disk`` (when given) is the bytes actually written to the source file — set
    it different from ``content`` to force a re-hash mismatch (IntegrityError). When
    ``stage_now`` the object's bytes are pre-published into the CAS (a teed object).
    Returns the recorded object hash (BLAKE3 of ``content``).
    """
    target = mount_point / relpath
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content if on_disk is None else on_disk)
    h = _digest(content)
    conn.execute(
        FILE_UPSERT_SQL,
        (drive, scan, scan, relpath, None, len(content), _NOW, _NOW, h,
         None, None, None, 0, None, None),
    )
    conn.execute(
        "INSERT OR IGNORE INTO objects (hash, size, state) VALUES (?,?,?)",
        (h, len(content), state),
    )
    if state != "pending":
        conn.execute("UPDATE objects SET state=?, staged_at=? WHERE hash=?", (state, _NOW, h))
    if disposition:
        conn.execute(
            "INSERT INTO classifications "
            "(hash, stage, tier, source, category, status, created_at) "
            "VALUES (?, 'disposition', 'rule', ?, ?, 'proposed', ?)",
            (h, "rule:seed", disposition, _NOW),
        )
    if stage_now:
        assert staging_root is not None
        staging_root.mkdir(parents=True, exist_ok=True)
        cas_store.stage_object(os.fspath(target), os.fspath(staging_root), h)
        conn.execute("UPDATE objects SET state='staged', staged_at=? WHERE hash=?", (_NOW, h))
    conn.commit()
    return h


def _open(catalog: Path) -> sqlite3.Connection:
    conn = db.connect(os.fspath(catalog))
    migrations.apply(conn)
    return conn


def _query(catalog: Path, sql: str, params=()):
    conn = sqlite3.connect(f"file:{catalog}?mode=ro", uri=True)
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def _state(catalog: Path, h: bytes) -> str | None:
    rows = _query(catalog, "SELECT state FROM objects WHERE hash=?", (h,))
    return rows[0][0] if rows else None


def _status(catalog: Path, slug: str) -> str:
    return _query(catalog, "SELECT status FROM drives WHERE slug=?", (slug,))[0][0]


# ── tests ───────────────────────────────────────────────────────────────────
def test_ingest_stages_exact_keep_set(tmp_path):
    catalog = tmp_path / "catalog.sqlite"
    dest = tmp_path / "dest"
    (dest / "staging").mkdir(parents=True)
    staging_root = dest / "staging"
    src = tmp_path / "src"
    config = _write_config(tmp_path, catalog, dest)

    conn = _open(catalog)
    try:
        drive, scan = _seed_drive(conn, "d0", src)
        keep_a = _seed_object(conn, drive, scan, src, "docs/a.txt", b"keep A\n" * 9,
                              disposition="keep")
        keep_b = _seed_object(conn, drive, scan, src, "docs/b.txt", b"keep B\n" * 9,
                              disposition="keep")
        skip_c = _seed_object(conn, drive, scan, src, "cache/j.tmp", b"junk C\n" * 9,
                              disposition="skip:cache")
    finally:
        conn.close()
    _seed_preflight_pass(catalog, os.fspath(dest))

    lines = ingest_cmd.run(config, "d0")

    assert _state(catalog, keep_a) == "staged"
    assert _state(catalog, keep_b) == "staged"
    assert _state(catalog, skip_c) == "pending"  # skip is NEVER staged (FR-I2)
    assert os.path.exists(cas_store.cas_object_path(os.fspath(staging_root), keep_a))
    assert os.path.exists(cas_store.cas_object_path(os.fspath(staging_root), keep_b))
    assert not os.path.exists(cas_store.cas_object_path(os.fspath(staging_root), skip_c))
    assert _status(catalog, "d0") == "ingested"
    assert any("Ingested 'd0'" in ln for ln in lines)


def test_advance_gate_requires_zero_pending_keeps(tmp_path):
    catalog = tmp_path / "catalog.sqlite"
    dest = tmp_path / "dest"
    (dest / "staging").mkdir(parents=True)
    src = tmp_path / "src"
    config = _write_config(tmp_path, catalog, dest)

    conn = _open(catalog)
    try:
        drive, scan = _seed_drive(conn, "d0", src)
        good = _seed_object(conn, drive, scan, src, "docs/good.txt", b"good\n" * 9,
                            disposition="keep")
        # Recorded hash is of "correct" bytes, but the on-disk source holds different
        # bytes → stage_object re-hash mismatch → IntegrityError → stays pending.
        bad = _seed_object(conn, drive, scan, src, "docs/bad.txt", b"correct payload\n" * 9,
                           disposition="keep", on_disk=b"CORRUPTED payload\n" * 9)
    finally:
        conn.close()
    _seed_preflight_pass(catalog, os.fspath(dest))

    ingest_cmd.run(config, "d0")
    assert _state(catalog, good) == "staged"
    assert _state(catalog, bad) == "pending"  # IntegrityError → never staged (FR-I4)
    assert _status(catalog, "d0") == "classified"  # gate holds (FR-I2)

    # Fix the source bytes; a clean re-run completes the keep set and advances.
    (src / "docs" / "bad.txt").write_bytes(b"correct payload\n" * 9)
    ingest_cmd.run(config, "d0")
    assert _state(catalog, bad) == "staged"
    assert _status(catalog, "d0") == "ingested"


def test_tally_from_committed_state(tmp_path):
    catalog = tmp_path / "catalog.sqlite"
    dest = tmp_path / "dest"
    (dest / "staging").mkdir(parents=True)
    src = tmp_path / "src"
    config = _write_config(tmp_path, catalog, dest)

    conn = _open(catalog)
    try:
        drive, scan = _seed_drive(conn, "d0", src)
        keep_hashes = [
            _seed_object(conn, drive, scan, src, f"docs/k{i}.txt", f"keep {i}\n".encode() * 9,
                         disposition="keep")
            for i in range(4)
        ]
        _seed_object(conn, drive, scan, src, "cache/x.tmp", b"skip x\n" * 9,
                     disposition="skip:cache")
    finally:
        conn.close()
    _seed_preflight_pass(catalog, os.fspath(dest))

    ingest_cmd.run(config, "d0")

    # The staged-keep tally MUST equal the direct committed-state COUNT (D2-13),
    # scoped to the drive's keep-set.
    placeholders = ",".join("?" for _ in keep_hashes)
    (committed,) = _query(
        catalog,
        f"SELECT COUNT(*) FROM objects WHERE state IN ('staged','archived') "
        f"AND hash IN ({placeholders})",
        tuple(keep_hashes),
    )[0]
    assert committed == 4
    # No in-memory counter: recomputing the module's own tally SQL agrees.
    from diskarchiver.commands import ingest as impl
    ro = sqlite3.connect(f"file:{catalog}?mode=ro", uri=True)
    try:
        (drive_id,) = ro.execute("SELECT id FROM drives WHERE slug='d0'").fetchone()
        (tally,) = ro.execute(impl._STAGED_KEEP_COUNT_SQL, (drive_id,)).fetchone()
    finally:
        ro.close()
    assert tally == 4


def test_snapshot_fires_on_drive_ingested(tmp_path):
    catalog = tmp_path / "catalog.sqlite"
    dest = tmp_path / "dest"
    (dest / "staging").mkdir(parents=True)
    src = tmp_path / "src"
    config = _write_config(tmp_path, catalog, dest)

    conn = _open(catalog)
    try:
        drive, scan = _seed_drive(conn, "d0", src)
        _seed_object(conn, drive, scan, src, "docs/a.txt", b"keep A\n" * 9, disposition="keep")
    finally:
        conn.close()
    _seed_preflight_pass(catalog, os.fspath(dest))

    ingest_cmd.run(config, "d0")
    assert _status(catalog, "d0") == "ingested"

    # (a) a verified catalog snapshot was published to the destination.
    published = list(dest.glob("catalog.*.sqlite")) + [dest / "catalog.sqlite"]
    published = [p for p in published if p.exists()]
    assert published, "a drive-ingested snapshot must be published to the destination"
    snap = sqlite3.connect(f"file:{published[0]}?mode=ro", uri=True)
    try:
        assert snap.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        snap.close()

    # (b) a `snapshot` event carries trigger='drive-ingested'.
    details = [
        json.loads(d)
        for (d,) in _query(catalog, "SELECT detail FROM events WHERE kind='snapshot'")
        if d
    ]
    assert any(x.get("trigger") == "drive-ingested" for x in details)

    # A drive that STAYS classified fires no drive-ingested snapshot.
    dest2 = tmp_path / "dest2"
    (dest2 / "staging").mkdir(parents=True)
    catalog2 = tmp_path / "catalog2.sqlite"
    config2 = tmp_path / "cfg2.toml"
    config2.write_text(
        f'catalog_path = "{catalog2.as_posix()}"\ndestination = "{dest2.as_posix()}"\n'
        f"[pipeline]\nbatch_rows = 1\nbatch_seconds = 0.05\n"
    )
    src2 = tmp_path / "src2"
    conn2 = _open(catalog2)
    try:
        d2, s2 = _seed_drive(conn2, "d2", src2)
        _seed_object(conn2, d2, s2, src2, "docs/bad.txt", b"correct\n" * 9,
                     disposition="keep", on_disk=b"WRONG\n" * 9)  # forces classified
    finally:
        conn2.close()
    _seed_preflight_pass(catalog2, os.fspath(dest2))
    ingest_cmd.run(os.fspath(config2), "d2")
    assert _status(catalog2, "d2") == "classified"
    assert _query(catalog2, "SELECT COUNT(*) FROM events WHERE kind='snapshot'")[0][0] == 0
    assert not (dest2 / "catalog.sqlite").exists()


def test_teed_then_skipped_cleaned_and_not_counted(tmp_path):
    catalog = tmp_path / "catalog.sqlite"
    dest = tmp_path / "dest"
    staging_root = dest / "staging"
    staging_root.mkdir(parents=True)
    src = tmp_path / "src"
    config = _write_config(tmp_path, catalog, dest)

    conn = _open(catalog)
    try:
        drive, scan = _seed_drive(conn, "d0", src)
        keep = _seed_object(conn, drive, scan, src, "docs/keep.txt", b"keep\n" * 9,
                            disposition="keep")
        # A broad-teed object (state='staged', bytes in CAS) whose disposition is skip.
        teed = _seed_object(
            conn, drive, scan, src, "cache/teed.tmp", b"teed then skipped\n" * 9,
            disposition="skip:cache", stage_now=True, staging_root=staging_root,
        )
    finally:
        conn.close()
    _seed_preflight_pass(catalog, os.fspath(dest))

    # Pre-condition: the teed object IS staged and present in the CAS before ingest.
    assert _state(catalog, teed) == "staged"
    assert os.path.exists(cas_store.cas_object_path(os.fspath(staging_root), teed))

    ingest_cmd.run(config, "d0")

    # The teed-then-skipped object's CAS bytes are reclaimed and it is reset pending.
    assert not os.path.exists(cas_store.cas_object_path(os.fspath(staging_root), teed))
    assert _state(catalog, teed) == "pending"
    # It is NOT counted as staged-keep; only the genuine keep object is.
    assert _state(catalog, keep) == "staged"
    (staged_keep,) = _query(
        catalog, "SELECT COUNT(*) FROM objects WHERE state='staged'"
    )[0]
    assert staged_keep == 1
    assert _status(catalog, "d0") == "ingested"


def test_never_stage_known(tmp_path):
    catalog = tmp_path / "catalog.sqlite"
    dest = tmp_path / "dest"
    staging_root = dest / "staging"
    staging_root.mkdir(parents=True)
    src = tmp_path / "src"
    config = _write_config(tmp_path, catalog, dest)

    conn = _open(catalog)
    try:
        drive, scan = _seed_drive(conn, "d0", src)
        already = _seed_object(
            conn, drive, scan, src, "docs/already.txt", b"already\n" * 9,
            disposition="keep", stage_now=True, staging_root=staging_root,
        )
        fresh = _seed_object(conn, drive, scan, src, "docs/fresh.txt", b"fresh\n" * 9,
                             disposition="keep")
    finally:
        conn.close()
    _seed_preflight_pass(catalog, os.fspath(dest))

    cas_path = cas_store.cas_object_path(os.fspath(staging_root), already)
    before = os.stat(cas_path).st_ino

    ingest_cmd.run(config, "d0")

    # The already-staged object is not re-copied (§11.2.1): same inode, still staged.
    assert _state(catalog, already) == "staged"
    assert os.stat(cas_path).st_ino == before
    assert _state(catalog, fresh) == "staged"
    assert _status(catalog, "d0") == "ingested"


def test_pending_completes_deferred_on_reattach(tmp_path):
    catalog = tmp_path / "catalog.sqlite"
    # Destination does not exist yet ⇒ ingest defers (FR-I5).
    dest = tmp_path / "late-dest"
    src = tmp_path / "src"
    config = _write_config(tmp_path, catalog, dest)

    conn = _open(catalog)
    try:
        drive, scan = _seed_drive(conn, "d0", src)
        keep = _seed_object(conn, drive, scan, src, "docs/a.txt", b"keep A\n" * 9,
                            disposition="keep")
    finally:
        conn.close()

    # (1) Destination absent → graceful degrade, status held classified, nothing staged.
    lines = ingest_cmd.run(config, "d0")
    assert _state(catalog, keep) == "pending"
    assert _status(catalog, "d0") == "classified"
    assert any("deferred" in ln.lower() for ln in lines)
    kinds = [k for (k,) in _query(catalog, "SELECT kind FROM events WHERE subject='d0'")]
    assert "ingest-deferred" in kinds

    # (2) Re-attach the destination + pass preflight, then `ingest --pending`.
    (dest / "staging").mkdir(parents=True)
    _seed_preflight_pass(catalog, os.fspath(dest))
    ingest_cmd.run(config, None, pending=True)
    assert _state(catalog, keep) == "staged"
    assert _status(catalog, "d0") == "ingested"
    assert os.path.exists(cas_store.cas_object_path(os.fspath(dest / "staging"), keep))


def test_pending_destination_absent_degrades_gracefully(tmp_path):
    catalog = tmp_path / "catalog.sqlite"
    dest = tmp_path / "never-dest"  # never created
    config = _write_config(tmp_path, catalog, dest)

    conn = _open(catalog)
    try:
        drive, scan = _seed_drive(conn, "d0", tmp_path / "src")
        _seed_object(conn, drive, scan, tmp_path / "src", "docs/a.txt", b"k\n" * 9,
                     disposition="keep")
    finally:
        conn.close()

    lines = ingest_cmd.run(config, None, pending=True)
    assert any("nothing completed" in ln.lower() for ln in lines)
    assert _status(catalog, "d0") == "classified"


def test_no_persisted_deferred_queue_structure():
    """§11.1: the deferred set is a catalog query only — no new table/file/queue."""
    src_path = Path(ingest_cmd.__file__).read_text()
    lowered = src_path.lower()
    assert "create table" not in lowered  # no schema addition in the ingest module
    # The deferred queue is a SELECT over committed rows, not a persisted structure.
    assert "_deferred_drives_sql" in lowered
    assert "select distinct d.id, d.slug, d.mount_point" in lowered


def test_skip_never_staged(tmp_path):
    catalog = tmp_path / "catalog.sqlite"
    dest = tmp_path / "dest"
    (dest / "staging").mkdir(parents=True)
    src = tmp_path / "src"
    config = _write_config(tmp_path, catalog, dest)

    conn = _open(catalog)
    try:
        drive, scan = _seed_drive(conn, "d0", src)
        for i in range(3):
            _seed_object(conn, drive, scan, src, f"cache/j{i}.tmp", f"junk {i}\n".encode() * 9,
                         disposition="skip:cache")
    finally:
        conn.close()
    _seed_preflight_pass(catalog, os.fspath(dest))

    ingest_cmd.run(config, "d0")
    assert _query(catalog, "SELECT COUNT(*) FROM objects WHERE state='staged'")[0][0] == 0
    # A fully-skipped drive has zero pending keeps → it still advances (nothing to stage).
    assert _status(catalog, "d0") == "ingested"


def test_preflight_not_passed_refuses(tmp_path):
    import click
    import pytest

    catalog = tmp_path / "catalog.sqlite"
    dest = tmp_path / "dest"
    (dest / "staging").mkdir(parents=True)
    src = tmp_path / "src"
    config = _write_config(tmp_path, catalog, dest)

    conn = _open(catalog)
    try:
        drive, scan = _seed_drive(conn, "d0", src)
        _seed_object(conn, drive, scan, src, "docs/a.txt", b"keep\n" * 9, disposition="keep")
    finally:
        conn.close()
    # Destination exists but NO preflight verdict → FR-I7 hard refuse.
    with pytest.raises(click.ClickException) as exc:
        ingest_cmd.run(config, "d0")
    assert "preflight" in str(exc.value).lower()
    assert _status(catalog, "d0") == "classified"
