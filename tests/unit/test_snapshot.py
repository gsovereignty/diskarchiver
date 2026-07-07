"""Unit tests for the crash-safe catalog snapshot (FR-I6, NFR-5, D2-21, Q-31).

Enforces the block-on-HIGH invariant T-02-11-01: a snapshot only reaches the
destination once its LOCAL copy passes ``integrity_check``; a torn/corrupt copy
never overwrites the last-known-good, and rotation never drops it. The SQLite
machinery stays on local storage (G-15); only the finished file crosses.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

import pytest

from diskarchiver import events, snapshot
from diskarchiver.catalog import db, migrations


def _make_catalog(path: Path, *, n_files: int = 5) -> None:
    """Build a small, valid file-backed catalog with ``n_files`` rows in ``files``."""
    conn = db.connect(os.fspath(path))
    migrations.apply(conn)
    now = events.utc_now()
    conn.execute(
        "INSERT INTO devices (slug, physical_desc, created_at, updated_at) VALUES (?,?,?,?)",
        ("dev-1", "black test usb", now, now),
    )
    conn.execute(
        "INSERT INTO drives (device_id, slug, media_kind, created_at, updated_at) "
        "VALUES (1,?,?,?,?)",
        ("drive-1", "flash", now, now),
    )
    conn.execute(
        "INSERT INTO scans (drive_id, started_at, status, tool_version) VALUES (1,?,?,?)",
        (now, "complete", "test"),
    )
    for i in range(n_files):
        conn.execute(
            "INSERT INTO files (drive_id, first_scan_id, scan_id, path, size, hash) "
            "VALUES (1,1,1,?,?,?)",
            (f"file_{i:03d}.bin", 100 + i, bytes([i]) * 32),
        )
    conn.commit()
    conn.close()


def _files_count(catalog: Path) -> int:
    conn = sqlite3.connect(f"file:{catalog}?mode=ro", uri=True)
    try:
        return conn.execute("SELECT count(*) FROM files").fetchone()[0]
    finally:
        conn.close()


def _integrity_ok(path: Path) -> bool:
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        conn.close()


def _published(dest: Path) -> list[Path]:
    """Timestamped published snapshots (excludes the bare canonical pointer)."""
    return sorted(p for p in dest.glob("catalog.*.sqlite"))


# ── verified snapshot lands + is queryable ────────────────────────────────────


def test_snapshot_lands_and_passes_integrity_check(tmp_path):
    catalog = tmp_path / "catalog.sqlite"
    dest = tmp_path / "dest"
    dest.mkdir()
    _make_catalog(catalog, n_files=7)

    result = snapshot.snapshot_catalog(os.fspath(catalog), os.fspath(dest))

    canonical = dest / snapshot.CANONICAL_NAME
    published = Path(result["path"])
    assert canonical.exists()
    assert published.exists()
    assert _integrity_ok(canonical)
    assert _integrity_ok(published)
    # Row count of the snapshot equals the live catalog's (representative query).
    assert _files_count(canonical) == _files_count(catalog) == 7
    assert result["method"] == "backup"


# ── G-15: SQLite machinery runs on LOCAL storage, not the destination ──────────


def test_backup_machinery_runs_on_local_storage_only(tmp_path):
    catalog = tmp_path / "catalog.sqlite"
    dest = tmp_path / "dest"
    dest.mkdir()
    _make_catalog(catalog)

    snapshot.snapshot_catalog(os.fspath(catalog), os.fspath(dest))

    # No leftover .snap.tmp backup artifact inside the destination (it is built
    # beside the catalog on local storage). Only published files + the pointer
    # remain — the transient uuid dest-copy temp is renamed away.
    assert list(dest.glob("*.snap.tmp")) == []
    assert list(dest.glob(".catalog.*.tmp")) == []
    # And no local temp leaked beside the catalog either (finally cleanup).
    assert list(tmp_path.glob("*.snap.tmp")) == []


# ── integrity gate blocks a bad backup BEFORE any destination write ────────────


def test_bad_integrity_blocks_publish_and_leaves_last_good_intact(tmp_path, monkeypatch):
    catalog = tmp_path / "catalog.sqlite"
    dest = tmp_path / "dest"
    dest.mkdir()
    _make_catalog(catalog)

    # Publish one good snapshot first (the last-known-good).
    snapshot.snapshot_catalog(os.fspath(catalog), os.fspath(dest))
    canonical = dest / snapshot.CANONICAL_NAME
    good_bytes = canonical.read_bytes()
    good_published = _published(dest)

    # Now make the NEXT backup produce a corrupt local temp.
    def _corrupt(source, local_tmp, use_vacuum):  # noqa: ARG001
        Path(local_tmp).write_bytes(b"this is not a sqlite database at all")
        return "backup"

    monkeypatch.setattr(snapshot, "_build_local_snapshot", _corrupt)

    with pytest.raises(snapshot.SnapshotError):
        snapshot.snapshot_catalog(os.fspath(catalog), os.fspath(dest))

    # The destination canonical file is byte-identical to the prior good copy.
    assert canonical.read_bytes() == good_bytes
    assert _integrity_ok(canonical)
    # No new published snapshot appeared; no stray dest temp remains.
    assert _published(dest) == good_published
    assert list(dest.glob(".catalog.*.tmp")) == []


# ── atomic publish: a mid-copy raise never leaves a partial canonical ──────────


def test_partial_copy_failure_never_touches_canonical(tmp_path, monkeypatch):
    catalog = tmp_path / "catalog.sqlite"
    dest = tmp_path / "dest"
    dest.mkdir()
    _make_catalog(catalog)

    snapshot.snapshot_catalog(os.fspath(catalog), os.fspath(dest))
    canonical = dest / snapshot.CANONICAL_NAME
    good_bytes = canonical.read_bytes()

    real_copyfile = snapshot.shutil.copyfile

    def _partial_then_raise(src, dst, *args, **kwargs):
        # Write a truncated partial to the destination temp, then fail.
        Path(dst).write_bytes(Path(src).read_bytes()[:64])
        raise OSError("simulated copy failure mid-publish")

    monkeypatch.setattr(snapshot.shutil, "copyfile", _partial_then_raise)

    with pytest.raises(OSError, match="simulated copy failure"):
        snapshot.snapshot_catalog(os.fspath(catalog), os.fspath(dest))

    monkeypatch.setattr(snapshot.shutil, "copyfile", real_copyfile)
    # Canonical unchanged; the partial dest temp was discarded.
    assert canonical.read_bytes() == good_bytes
    assert _integrity_ok(canonical)
    assert list(dest.glob(".catalog.*.tmp")) == []


# ── rotation: keep exactly N, publish-before-prune ─────────────────────────────


def test_rotation_keeps_n_and_newest_present(tmp_path):
    catalog = tmp_path / "catalog.sqlite"
    dest = tmp_path / "dest"
    dest.mkdir()
    _make_catalog(catalog)

    paths = []
    for _ in range(3):
        r = snapshot.snapshot_catalog(os.fspath(catalog), os.fspath(dest), keep=2)
        paths.append(Path(r["path"]))

    remaining = _published(dest)
    assert len(remaining) == 2, remaining
    # The newest (last published) is retained; the oldest was pruned.
    assert paths[-1] in remaining
    assert paths[0] not in remaining


def test_rotation_prunes_strictly_after_publish(tmp_path, monkeypatch):
    catalog = tmp_path / "catalog.sqlite"
    dest = tmp_path / "dest"
    dest.mkdir()
    _make_catalog(catalog)
    # Seed two snapshots so a third with keep=1 will prune.
    snapshot.snapshot_catalog(os.fspath(catalog), os.fspath(dest), keep=5)
    snapshot.snapshot_catalog(os.fspath(catalog), os.fspath(dest), keep=5)

    order: list[str] = []
    real_replace = os.replace
    real_unlink = os.unlink

    def _traced_replace(src, dst):
        # Record only publishes of a canonical/timestamped file (ignore temp churn).
        if os.path.basename(dst).startswith("catalog"):
            order.append("replace")
        return real_replace(src, dst)

    def _traced_unlink(path):
        if os.path.basename(path).startswith("catalog.") and str(path).endswith(".sqlite"):
            order.append("prune")
        return real_unlink(path)

    monkeypatch.setattr(snapshot.os, "replace", _traced_replace)
    monkeypatch.setattr(snapshot.os, "unlink", _traced_unlink)

    snapshot.snapshot_catalog(os.fspath(catalog), os.fspath(dest), keep=1)

    # A publish (replace) happens before any prune (unlink) — never delete-then-write.
    assert "replace" in order and "prune" in order
    assert order.index("replace") < order.index("prune")


def test_rotation_never_drops_last_good(tmp_path):
    catalog = tmp_path / "catalog.sqlite"
    dest = tmp_path / "dest"
    dest.mkdir()
    _make_catalog(catalog)

    # keep=0 would mathematically prune everything — the last-good must survive.
    r = snapshot.snapshot_catalog(os.fspath(catalog), os.fspath(dest), keep=0)

    remaining = _published(dest)
    assert len(remaining) == 1
    assert remaining[0] == Path(r["path"])
    assert _integrity_ok(remaining[0])


# ── VACUUM INTO fallback yields a valid snapshot ───────────────────────────────


def test_vacuum_into_fallback_forced(tmp_path):
    catalog = tmp_path / "catalog.sqlite"
    dest = tmp_path / "dest"
    dest.mkdir()
    _make_catalog(catalog, n_files=6)

    result = snapshot.snapshot_catalog(os.fspath(catalog), os.fspath(dest), use_vacuum=True)

    assert result["method"] == "vacuum"
    canonical = dest / snapshot.CANONICAL_NAME
    assert _integrity_ok(canonical)
    assert _files_count(canonical) == 6


def test_backup_starvation_falls_back_to_vacuum(tmp_path, monkeypatch):
    catalog = tmp_path / "catalog.sqlite"
    dest = tmp_path / "dest"
    dest.mkdir()
    _make_catalog(catalog, n_files=4)

    # Simulate the §11.1 hot writer starving backup(): the read connection's
    # backup() raises OperationalError, so _build_local_snapshot must fall back to
    # VACUUM INTO on the SAME connection. Wrap connect_readonly to inject that.
    real_connect_ro = snapshot.db.connect_readonly

    class _StarvingConn:
        def __init__(self, inner):
            self._inner = inner

        def backup(self, *args, **kwargs):
            raise sqlite3.OperationalError("database is locked")

        def __getattr__(self, name):
            return getattr(self._inner, name)

    monkeypatch.setattr(
        snapshot.db, "connect_readonly", lambda p: _StarvingConn(real_connect_ro(p))
    )

    result = snapshot.snapshot_catalog(os.fspath(catalog), os.fspath(dest))

    assert result["method"] == "vacuum"
    assert _integrity_ok(dest / snapshot.CANONICAL_NAME)
    assert _files_count(dest / snapshot.CANONICAL_NAME) == 4


# ── FR-R4 audit dual-write when a live conn is supplied ────────────────────────


def test_snapshot_emits_event_when_conn_supplied(tmp_path):
    catalog = tmp_path / "catalog.sqlite"
    dest = tmp_path / "dest"
    dest.mkdir()
    _make_catalog(catalog)

    conn = db.connect(os.fspath(catalog))
    migrations.apply(conn)
    try:
        snapshot.snapshot_catalog(os.fspath(catalog), os.fspath(dest), conn=conn)
        conn.commit()
        row = conn.execute(
            "SELECT kind, detail FROM events WHERE kind='snapshot' ORDER BY id DESC LIMIT 1"
        ).fetchone()
    finally:
        conn.close()

    assert row is not None
    assert row[0] == "snapshot"
    import json

    detail = json.loads(row[1])
    assert detail["trigger"] == "manual"
    assert detail["method"] in {"backup", "vacuum"}
    assert detail["path"].endswith(".sqlite")


def test_snapshot_without_conn_still_publishes(tmp_path):
    catalog = tmp_path / "catalog.sqlite"
    dest = tmp_path / "dest"
    dest.mkdir()
    _make_catalog(catalog)

    result = snapshot.snapshot_catalog(os.fspath(catalog), os.fspath(dest), conn=None)

    assert _integrity_ok(dest / snapshot.CANONICAL_NAME)
    assert Path(result["path"]).exists()


# ── the reusable auto-trigger entry point (02-13 wires the call SITE) ──────────


def _last_snapshot_detail(catalog: Path) -> dict:
    import json

    conn = sqlite3.connect(f"file:{catalog}?mode=ro", uri=True)
    try:
        row = conn.execute(
            "SELECT detail FROM events WHERE kind='snapshot' ORDER BY id DESC LIMIT 1"
        ).fetchone()
    finally:
        conn.close()
    return json.loads(row[0]) if row and row[0] else {}


def test_drive_ingested_trigger_publishes_and_emits(tmp_path):
    """The exact call commands/ingest.py (02-13) makes on advance to `ingested`."""
    catalog = tmp_path / "catalog.sqlite"
    dest = tmp_path / "dest"
    dest.mkdir()
    _make_catalog(catalog)

    conn = db.connect(os.fspath(catalog))
    migrations.apply(conn)
    try:
        result = snapshot.snapshot_catalog(
            os.fspath(catalog), os.fspath(dest), trigger="drive-ingested", conn=conn
        )
        conn.commit()
    finally:
        conn.close()

    assert _integrity_ok(dest / snapshot.CANONICAL_NAME)
    assert Path(result["path"]).exists()
    detail = _last_snapshot_detail(catalog)
    assert detail["trigger"] == "drive-ingested"


# ── the manual `snapshot` command (commands/snapshot.py) ───────────────────────


def _config_for(catalog: Path, tmp_path: Path) -> Path:
    config = tmp_path / "diskarchiver.toml"
    config.write_text(f'catalog_path = "{catalog}"\n')
    return config


def test_command_publishes_and_emits_manual_event(tmp_path):
    from diskarchiver.commands import snapshot as cmd

    catalog = tmp_path / "catalog.sqlite"
    dest = tmp_path / "dest"
    dest.mkdir()
    _make_catalog(catalog)
    config = _config_for(catalog, tmp_path)

    lines = cmd.run(os.fspath(config), os.fspath(dest))

    assert any("Snapshot published" in line for line in lines)
    assert _integrity_ok(dest / snapshot.CANONICAL_NAME)
    detail = _last_snapshot_detail(catalog)
    assert detail["trigger"] == "manual"


def test_command_missing_dest_raises_clean_error(tmp_path):
    import click

    from diskarchiver.commands import snapshot as cmd

    catalog = tmp_path / "catalog.sqlite"
    _make_catalog(catalog)
    config = _config_for(catalog, tmp_path)

    with pytest.raises(click.ClickException):
        cmd.run(os.fspath(config), None)
    with pytest.raises(click.ClickException):
        cmd.run(os.fspath(config), os.fspath(tmp_path / "does-not-exist"))


def test_command_snapshot_error_becomes_clickexception(tmp_path, monkeypatch):
    import click

    from diskarchiver.commands import snapshot as cmd

    catalog = tmp_path / "catalog.sqlite"
    dest = tmp_path / "dest"
    dest.mkdir()
    _make_catalog(catalog)
    config = _config_for(catalog, tmp_path)

    def _boom(*args, **kwargs):
        raise snapshot.SnapshotError("corrupt backup")

    monkeypatch.setattr(snapshot, "snapshot_catalog", _boom)

    with pytest.raises(click.ClickException, match="NOT published"):
        cmd.run(os.fspath(config), os.fspath(dest))
