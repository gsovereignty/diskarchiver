"""``register`` integration tests (FR-D1).

Covers the mandatory free-text physical description (refused when empty) and that
the full FR-D1 identity — including free space (B2) and the canonical
``fs_signature`` (fstype|label|hw_serial|capacity) — is persisted.
"""

from __future__ import annotations

import os
import sqlite3

from diskarchiver.cli import main


def _cfg(tmp_path):
    catalog = tmp_path / "catalog.sqlite"
    config = tmp_path / "diskarchiver.toml"
    config.write_text(f'catalog_path = "{catalog}"\n')
    return catalog, config


def _install(monkeypatch, fake_platform):
    monkeypatch.setattr(
        "diskarchiver.platform.get_platform", lambda: fake_platform, raising=False
    )


def test_register_refuses_empty_physical_description(
    tmp_path, cli_runner, synthetic_tree, fake_platform, monkeypatch
):
    _install(monkeypatch, fake_platform)
    catalog, config = _cfg(tmp_path)
    src = os.fspath(synthetic_tree)
    r = cli_runner.invoke(
        main,
        ["--config", os.fspath(config), "register", src, "   ", "--slug", "x"],
    )
    assert r.exit_code != 0
    assert "physical description" in r.output.lower()
    # Nothing persisted.
    conn = sqlite3.connect(os.fspath(catalog))
    try:
        (count,) = conn.execute("SELECT count(*) FROM devices").fetchone()
    finally:
        conn.close()
    assert count == 0


def test_register_persists_identity_free_space_and_signature(
    tmp_path, cli_runner, synthetic_tree, fake_platform, monkeypatch
):
    _install(monkeypatch, fake_platform)
    catalog, config = _cfg(tmp_path)
    r = cli_runner.invoke(
        main,
        [
            "--config",
            os.fspath(config),
            "register",
            os.fspath(synthetic_tree),
            "black WD 64GB, sticker: photos",
            "--slug",
            "wd-photos",
        ],
    )
    assert r.exit_code == 0, r.output

    conn = sqlite3.connect(os.fspath(catalog))
    try:
        (desc,) = conn.execute(
            "SELECT physical_desc FROM devices WHERE slug='wd-photos'"
        ).fetchone()
        free, sig, uuid = conn.execute(
            "SELECT free_bytes, fs_signature, volume_uuid FROM drives WHERE slug='wd-photos'"
        ).fetchone()
    finally:
        conn.close()

    assert desc.strip() != ""
    assert free == 32 * 1024 * 1024 * 1024  # fake_platform free_bytes (B2)
    assert uuid == "FAKE-UUID-0000-0000"
    # Canonical 4-part signature incl hw_serial so no-UUID media can be matched.
    assert sig == f"apfs|TEST-USB|FAKESERIAL123|{64 * 1024 * 1024 * 1024}"


def test_register_interactive_picker_registers_selected_volume(
    tmp_path, cli_runner, fake_platform, monkeypatch
):
    # No path + no description: drive the numbered picker (select candidate 2) and
    # the description prompt, then register that exact mount via the shared core.
    _install(monkeypatch, fake_platform)
    catalog, config = _cfg(tmp_path)
    r = cli_runner.invoke(
        main,
        ["--config", os.fspath(config), "register", "--slug", "picked"],
        input="2\nblack WD 64GB, sticker: photos\n",
    )
    assert r.exit_code == 0, r.output
    # Picker rendered the distinguishing columns (label + free space) for candidate 2.
    assert "PHOTOS-WD" in r.output
    assert str(64 * 1024 * 1024 * 1024) in r.output  # candidate 2 free_bytes

    conn = sqlite3.connect(os.fspath(catalog))
    try:
        (mount,) = conn.execute(
            "SELECT json_extract(detail, '$.path') FROM events "
            "WHERE kind='register-path' AND subject='picked'"
        ).fetchone()
        (desc,) = conn.execute(
            "SELECT physical_desc FROM devices WHERE slug='picked'"
        ).fetchone()
    finally:
        conn.close()

    # The SELECTED candidate's mount is what was registered (not candidate 1).
    assert mount == "/Volumes/PHOTOS-WD"
    assert "black WD" in desc


def test_register_no_path_no_volumes_exits_cleanly(
    tmp_path, cli_runner, fake_platform, monkeypatch
):
    # No candidate volumes mounted: a clean ClickException, never a traceback, and
    # nothing persisted.
    fake_platform.list_volumes = lambda: []
    _install(monkeypatch, fake_platform)
    catalog, config = _cfg(tmp_path)
    r = cli_runner.invoke(main, ["--config", os.fspath(config), "register"])
    assert r.exit_code != 0
    assert "no candidate volumes" in r.output.lower()
    assert "Traceback" not in r.output

    conn = sqlite3.connect(os.fspath(catalog))
    try:
        (count,) = conn.execute("SELECT count(*) FROM devices").fetchone()
    finally:
        conn.close()
    assert count == 0
