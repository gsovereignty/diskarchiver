"""Slug behavior tests (D-03/B4): auto-suggest, override, uniqueness.

Exercises ``register`` through the CLI: a slug is auto-suggested from label +
media class, a user-supplied ``--slug`` is accepted after passing the uniqueness
check, and a duplicate slug is rejected.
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


def _device_slugs(catalog):
    conn = sqlite3.connect(os.fspath(catalog))
    try:
        return [row[0] for row in conn.execute("SELECT slug FROM devices ORDER BY id")]
    finally:
        conn.close()


def test_slug_auto_suggested_from_label_and_media(
    tmp_path, cli_runner, synthetic_tree, fake_platform, monkeypatch
):
    _install(monkeypatch, fake_platform)
    catalog, config = _cfg(tmp_path)
    r = cli_runner.invoke(
        main, ["--config", os.fspath(config), "register", os.fspath(synthetic_tree), "black wd"]
    )
    assert r.exit_code == 0, r.output
    # fake_platform: label "TEST-USB" + media_kind "flash" -> "test-usb-flash".
    assert _device_slugs(catalog) == ["test-usb-flash"]


def test_user_slug_override_accepted_after_uniqueness_check(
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
            "black wd",
            "--slug",
            "my-custom-slug",
        ],
    )
    assert r.exit_code == 0, r.output
    # The user value is persisted INSTEAD of the auto-suggestion (D-03/B4).
    slugs = _device_slugs(catalog)
    assert slugs == ["my-custom-slug"]
    assert "test-usb-flash" not in slugs


def test_duplicate_slug_rejected(
    tmp_path, cli_runner, synthetic_tree, fake_platform, monkeypatch
):
    _install(monkeypatch, fake_platform)
    catalog, config = _cfg(tmp_path)
    src = os.fspath(synthetic_tree)
    base = ["--config", os.fspath(config), "register", src, "black wd", "--slug", "dup"]

    r1 = cli_runner.invoke(main, base)
    assert r1.exit_code == 0, r1.output

    r2 = cli_runner.invoke(main, base)
    assert r2.exit_code != 0
    assert "already in use" in r2.output
    # Only the first registration persisted.
    assert _device_slugs(catalog) == ["dup"]
