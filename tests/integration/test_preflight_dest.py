"""Integration tests for ``preflight-dest`` (FR-I7/I8, NFR-10, D2-20).

Exercises the command's core fatal-vs-degrade verdict, the FR-I7 events
persistence, the non-zero HARD-BLOCK on the D2-20 fatal set, and the
``latest_preflight_verdict`` gate helper that capture/ingest/apply (02-12/02-13)
consume to refuse a bad destination (FR-I8).
"""

from __future__ import annotations

import errno
import json
import os

import click
import pytest

from diskarchiver.catalog import db, migrations
from diskarchiver.commands import preflight_dest
from diskarchiver.platform import base
from diskarchiver.platform.base import DestinationCapabilities


def _config(tmp_path) -> str:
    """Write a config TOML pointing the catalog into ``tmp_path`` and return it."""
    catalog = tmp_path / "catalog.sqlite"
    cfg_path = tmp_path / "diskarchiver.toml"
    with cfg_path.open("wb") as fh:
        fh.write(f'catalog_path = "{catalog.as_posix()}"\n'.encode())
    return os.fspath(cfg_path)


def _dest(tmp_path):
    dest = tmp_path / "dest"
    for sub in ("staging", "INGEST", "archive"):
        (dest / sub).mkdir(parents=True, exist_ok=True)
    return dest


def _open_catalog(tmp_path):
    catalog = tmp_path / "catalog.sqlite"
    conn = db.connect(os.fspath(catalog))
    migrations.apply(conn)
    return conn


def _healthy_caps(**overrides) -> DestinationCapabilities:
    base_facts = dict(
        same_filesystem=True,
        basic_rw=True,
        free_bytes=512 * 1024 * 1024 * 1024,
        birthtime_settable=True,
        case_sensitive=True,
        mtime_granularity_s=1e-9,
        max_component_bytes=255,
        max_path_bytes=4096,
        filename_ok=True,
        small_files_per_s=1000.0,
        probe_errors=(),
    )
    base_facts.update(overrides)
    return DestinationCapabilities(**base_facts)


class _FakePlatform:
    def __init__(self, caps: DestinationCapabilities):
        self._caps = caps

    def probe_destination(self, dest_root):  # noqa: ARG002 - verdict is knob-driven
        return self._caps


def _events(conn, dest):
    return conn.execute(
        "SELECT detail FROM events WHERE kind='preflight-dest' AND subject=? ORDER BY id",
        (os.path.abspath(dest),),
    ).fetchall()


def test_same_filesystem_dest_passes_and_emits_pass_event(tmp_path):
    cfg = _config(tmp_path)
    dest = _dest(tmp_path)

    lines = preflight_dest.run(cfg, os.fspath(dest))
    assert lines  # a report was rendered

    conn = _open_catalog(tmp_path)
    try:
        rows = _events(conn, dest)
        assert len(rows) == 1
        detail = json.loads(rows[0][0])
        assert detail["verdict"] == "pass"
        assert detail["same_filesystem"] is True
    finally:
        conn.close()


def test_exdev_cross_dir_rename_hard_blocks_and_records_fail(tmp_path, monkeypatch):
    cfg = _config(tmp_path)
    dest = _dest(tmp_path)
    real_replace = os.replace

    def fake_replace(src, dst, *a, **k):
        if os.path.dirname(src) != os.path.dirname(dst):
            raise OSError(errno.EXDEV, "Cross-device link")
        return real_replace(src, dst, *a, **k)

    monkeypatch.setattr(base.os, "replace", fake_replace)

    with pytest.raises(click.ClickException):
        preflight_dest.run(cfg, os.fspath(dest))

    conn = _open_catalog(tmp_path)
    try:
        rows = _events(conn, dest)
        assert len(rows) == 1
        detail = json.loads(rows[0][0])
        assert detail["verdict"] == "fail"
        assert "same_filesystem" in detail["fatal_failures"]
    finally:
        conn.close()


def test_free_space_unreportable_is_fatal(tmp_path, monkeypatch):
    cfg = _config(tmp_path)
    dest = _dest(tmp_path)
    fake = _FakePlatform(_healthy_caps(free_bytes=None, probe_errors=("free_bytes: EIO",)))
    monkeypatch.setattr(preflight_dest, "resolve_platform", lambda: fake)

    with pytest.raises(click.ClickException):
        preflight_dest.run(cfg, os.fspath(dest))

    conn = _open_catalog(tmp_path)
    try:
        detail = json.loads(_events(conn, dest)[0][0])
        assert detail["verdict"] == "fail"
        assert "free_bytes" in detail["fatal_failures"]
    finally:
        conn.close()


def test_degrade_only_dest_passes_with_warnings(tmp_path, monkeypatch):
    cfg = _config(tmp_path)
    dest = _dest(tmp_path)
    fake = _FakePlatform(
        _healthy_caps(
            birthtime_settable=False,  # APFS-absent set mechanism → warn (D2-19)
            case_sensitive=False,  # case-INSENSITIVE → warn, never block
            mtime_granularity_s=1.0,  # coarse → warn
        )
    )
    monkeypatch.setattr(preflight_dest, "resolve_platform", lambda: fake)

    lines = preflight_dest.run(cfg, os.fspath(dest))  # must NOT raise
    assert lines

    conn = _open_catalog(tmp_path)
    try:
        detail = json.loads(_events(conn, dest)[0][0])
        assert detail["verdict"] == "pass"
        assert "birthtime_settable" in detail["warnings"]
        assert "case_sensitive" in detail["warnings"]
    finally:
        conn.close()


def test_latest_preflight_verdict_read_back_gate(tmp_path, monkeypatch):
    cfg = _config(tmp_path)
    dest = _dest(tmp_path)
    other = _dest(tmp_path / "other")

    fake = _FakePlatform(_healthy_caps(same_filesystem=False))
    monkeypatch.setattr(preflight_dest, "resolve_platform", lambda: fake)
    with pytest.raises(click.ClickException):
        preflight_dest.run(cfg, os.fspath(dest))

    conn = _open_catalog(tmp_path)
    try:
        verdict = preflight_dest.latest_preflight_verdict(conn, os.fspath(dest))
        assert verdict["verdict"] == "fail"
        # An un-probed destination has no verdict → {} (gate refuses on absence).
        assert preflight_dest.latest_preflight_verdict(conn, os.fspath(other)) == {}
    finally:
        conn.close()


def test_json_output_carries_full_capability_set(tmp_path):
    cfg = _config(tmp_path)
    dest = _dest(tmp_path)

    lines = preflight_dest.run(cfg, os.fspath(dest), json_output=True)
    assert len(lines) == 1
    payload = json.loads(lines[0])
    assert isinstance(payload, dict)
    for key in ("same_filesystem", "free_bytes", "verdict"):
        assert key in payload
