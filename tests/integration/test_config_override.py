"""``--config <path>`` end-to-end override test (D-16/B3).

Asserts that a top-level ``--config`` pointing at a non-default catalog causes
that catalog to be used — and that the default ``./diskarchiver.toml`` /
``catalog.sqlite`` in the working directory is NOT created.
"""

from __future__ import annotations

import os
import sqlite3

from diskarchiver.cli import main


def _install(monkeypatch, fake_platform):
    monkeypatch.setattr(
        "diskarchiver.platform.get_platform", lambda: fake_platform, raising=False
    )


def test_config_override_selects_nondefault_catalog(
    tmp_path, cli_runner, synthetic_tree, fake_platform, monkeypatch
):
    _install(monkeypatch, fake_platform)

    # A catalog in a non-default location, named via an explicit --config file.
    override_dir = tmp_path / "elsewhere"
    override_dir.mkdir()
    override_catalog = override_dir / "custom-catalog.sqlite"
    config = tmp_path / "diskarchiver.toml"
    config.write_text(f'catalog_path = "{override_catalog}"\n')

    src = os.fspath(synthetic_tree)

    with cli_runner.isolated_filesystem():
        r = cli_runner.invoke(
            main,
            ["--config", os.fspath(config), "register", src, "black wd", "--slug", "cfg-test"],
        )
        assert r.exit_code == 0, r.output
        # The default working-dir catalog must NOT have been created.
        assert not os.path.exists("catalog.sqlite")
        assert not os.path.exists("diskarchiver.toml")

    # The override catalog exists and holds the registered drive.
    assert override_catalog.exists()
    conn = sqlite3.connect(os.fspath(override_catalog))
    try:
        slugs = [row[0] for row in conn.execute("SELECT slug FROM devices")]
    finally:
        conn.close()
    assert slugs == ["cfg-test"]
