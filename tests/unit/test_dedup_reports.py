"""``dupes`` + ``report`` command-verb tests (FR-Q1/Q2/Q3, D2-17, 02-14).

Exercises the two presentation verbs against a known multi-drive profile:

* ``dupes`` renders overall + per-drive duplicate factor, largest groups, and the
  per-drive novelty section; its ``--json`` carries ``overall``/``per_drive``/
  ``largest_groups``/``novelty``.
* ``report <kind>`` handles ``objects``/``locations`` (FR-Q1 location sets) and
  ``same-content``/``same-name`` (FR-Q3 drift); an unknown kind raises cleanly.
* Both verbs read through a read-only WAL connection and never take a write lock —
  proven by running a report while a separate write transaction is open
  (T-02-14-01).
"""

from __future__ import annotations

import json
import os

import click
import pytest

from diskarchiver.catalog import db, migrations
from diskarchiver.commands import dupes as dupes_cmd
from diskarchiver.commands import report as report_cmd

NOW = "2026-07-07T00:00:00Z"

O1 = b"\x01" * 32
O2 = b"\x02" * 32
O3 = b"\x03" * 32
O4 = b"\x04" * 32

# Same known profile as tests/integration/test_dedup.py: drive-a is a pure copy,
# 'backup.zip' is same-name/different-content, O1 is same-content/different-name.
_SIGHTINGS = [
    ("drive-a", "media/photo.jpg", O1, 100),
    ("drive-a", "docs/doc.pdf", O2, 200),
    ("drive-b", "media/photo.jpg", O1, 100),
    ("drive-b", "media/photo_backup.jpg", O1, 100),
    ("drive-b", "docs/doc.pdf", O2, 200),
    ("drive-b", "arch/backup.zip", O3, 50),
    ("drive-c", "media/photo_renamed.jpg", O1, 100),
    ("drive-c", "stuff/backup.zip", O4, 70),
]


def _seed(catalog_path: str) -> None:
    conn = db.connect(catalog_path)
    migrations.apply(conn)
    try:
        ids: dict[str, int] = {}
        for slug in ("drive-a", "drive-b", "drive-c"):
            dev = conn.execute(
                "INSERT INTO devices (slug, physical_desc, created_at, updated_at) "
                "VALUES (?,?,?,?)",
                (f"{slug}-dev", f"synthetic {slug}", NOW, NOW),
            ).lastrowid
            drv = conn.execute(
                "INSERT INTO drives (device_id, slug, media_kind, created_at, updated_at) "
                "VALUES (?,?,?,?,?)",
                (dev, slug, "flash", NOW, NOW),
            ).lastrowid
            scan = conn.execute(
                "INSERT INTO scans (drive_id, started_at, status, tool_version) VALUES (?,?,?,?)",
                (drv, NOW, "complete", "test"),
            ).lastrowid
            ids[slug] = int(drv)
            ids[f"{slug}:scan"] = int(scan)
        for slug, path, digest, size in _SIGHTINGS:
            conn.execute(
                "INSERT INTO files (drive_id, first_scan_id, scan_id, path, size, mtime, "
                "birthtime, hash, flags) VALUES (?,?,?,?,?,?,?,?,0)",
                (ids[slug], ids[f"{slug}:scan"], ids[f"{slug}:scan"], path, size, NOW, NOW, digest),
            )
        conn.execute(
            "INSERT INTO objects (hash, size) "
            "SELECT DISTINCT hash, size FROM files WHERE hash IS NOT NULL "
            "ON CONFLICT(hash) DO NOTHING"
        )
        conn.commit()
    finally:
        conn.close()


@pytest.fixture
def seeded(tmp_path):
    """Return (config_path, catalog_path) for a seeded known-profile catalog."""
    catalog_path = tmp_path / "catalog.sqlite"
    config_path = tmp_path / "diskarchiver.toml"
    config_path.write_text(f'catalog_path = "{catalog_path}"\n')
    _seed(os.fspath(catalog_path))
    return os.fspath(config_path), os.fspath(catalog_path)


# ── dupes (FR-Q2) ──────────────────────────────────────────────────────────────


def test_dupes_table_lists_slugs_and_novelty(seeded):
    config_path, _ = seeded
    lines = dupes_cmd.run(config_path, json_output=False)
    text = "\n".join(lines)
    for slug in ("drive-a", "drive-b", "drive-c"):
        assert slug in text
    # The novelty section is surfaced (the G2 carousel signal) and marks the pure copy.
    assert "NOVEL" in text.upper()
    assert "pure" in text.lower()  # drive-a flagged as a pure copy


def test_dupes_json_payload(seeded):
    config_path, _ = seeded
    payload = json.loads("\n".join(dupes_cmd.run(config_path, json_output=True)))
    assert set(payload) >= {"overall", "per_drive", "largest_groups", "novelty"}
    assert payload["overall"]["count_factor"] == pytest.approx(8 / 4)
    assert payload["overall"]["distinct_objects"] == 4

    # Largest group is O1 (on all 3 drives).
    assert payload["largest_groups"][0]["hash"] == O1.hex()
    assert payload["largest_groups"][0]["copies"] == 3

    nov = {r["slug"]: r for r in payload["novelty"]}
    assert nov["drive-a"]["pure_copy"] is True
    assert nov["drive-a"]["novel_bytes"] == 0
    assert nov["drive-b"]["novel_bytes"] == 50
    assert nov["drive-c"]["novel_bytes"] == 70


# ── report (FR-Q1 + FR-Q3) ──────────────────────────────────────────────────────


@pytest.mark.parametrize("kind", ["objects", "locations"])
def test_report_object_locations(seeded, kind):
    config_path, _ = seeded
    lines = report_cmd.run(config_path, kind, json_output=False)
    assert lines  # non-empty aligned table
    payload = json.loads("\n".join(report_cmd.run(config_path, kind, json_output=True)))
    rows = payload["rows"] if isinstance(payload, dict) else payload
    assert len(rows) == 8  # one row per (object, sighting)
    assert any(r["path"] == "arch/backup.zip" for r in rows)


def test_report_same_content(seeded):
    config_path, _ = seeded
    payload = json.loads("\n".join(report_cmd.run(config_path, "same-content", json_output=True)))
    rows = payload["rows"] if isinstance(payload, dict) else payload
    assert [r["hash"] for r in rows] == [O1.hex()]


def test_report_same_name(seeded):
    config_path, _ = seeded
    payload = json.loads("\n".join(report_cmd.run(config_path, "same-name", json_output=True)))
    rows = payload["rows"] if isinstance(payload, dict) else payload
    assert [r["basename"] for r in rows] == ["backup.zip"]


def test_report_unknown_kind_raises(seeded):
    config_path, _ = seeded
    with pytest.raises(click.ClickException):
        report_cmd.run(config_path, "bogus", json_output=False)


# ── Read-only WAL discipline: no write-lock contention (T-02-14-01) ─────────────


def test_reports_run_while_writer_holds_transaction(seeded):
    config_path, catalog_path = seeded
    writer = db.connect(catalog_path)
    try:
        # Hold an open (uncommitted) write transaction on the catalog.
        writer.execute(
            "INSERT INTO objects (hash, size) VALUES (?, ?)", (b"\x0f" * 32, 123)
        )
        # Both read commands must complete against the committed WAL snapshot without
        # blocking on the writer's lock.
        assert dupes_cmd.run(config_path, json_output=True)
        assert report_cmd.run(config_path, "objects", json_output=True)
    finally:
        writer.rollback()
        writer.close()
