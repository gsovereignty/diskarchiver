"""End-to-end walking-skeleton test (RED in Plan 01-01, GREEN in Plan 01-02).

Drives the full M0 slice against a synthetic tree with a fake platform:

    register -> attach --confirm -> scan -> status

and asserts every step exits 0, that at least one ``files`` row lands with a
non-NULL BLAKE3 hash, and that ``status`` reports the slug and a byte count.

In Plan 01-01 the four CLI verbs are deliberate stubs that raise
``NotImplementedError``; this test therefore FAILS here (the RED state). Plan
01-02 wires the real scan pipeline and commands and turns it GREEN.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from diskarchiver.cli import main

SLUG = "test-usb"


def _install_fake_platform(monkeypatch, fake_platform) -> None:
    """Best-effort injection of the fake platform.

    The platform module does not exist yet in Plan 01-01; guarding the patch
    keeps this test a clean *failure* at the first exit-code assertion rather
    than an import error during setup.
    """
    try:  # pragma: no cover - trivial wiring guard
        import diskarchiver.platform as platform_pkg  # noqa: F401
    except ImportError:
        return
    monkeypatch.setattr(
        "diskarchiver.platform.get_platform", lambda: fake_platform, raising=False
    )


def _files_with_hash(catalog_path: Path) -> int:
    conn = sqlite3.connect(os.fspath(catalog_path))
    try:
        (count,) = conn.execute(
            "SELECT count(*) FROM files WHERE hash IS NOT NULL"
        ).fetchone()
        return count
    finally:
        conn.close()


def test_skeleton_register_attach_scan_status(
    tmp_path, cli_runner, synthetic_tree, fake_platform, monkeypatch
):
    _install_fake_platform(monkeypatch, fake_platform)

    catalog_path = tmp_path / "catalog.sqlite"
    config_path = tmp_path / "diskarchiver.toml"
    config_path.write_text(f'catalog_path = "{catalog_path}"\n')

    source = os.fspath(synthetic_tree)
    cfg = ["--config", os.fspath(config_path)]

    r = cli_runner.invoke(main, [*cfg, "register", source, "black WD usb", "--slug", SLUG])
    assert r.exit_code == 0, r.output

    r = cli_runner.invoke(main, [*cfg, "attach", source, "--confirm", SLUG])
    assert r.exit_code == 0, r.output

    r = cli_runner.invoke(main, [*cfg, "scan", SLUG])
    assert r.exit_code == 0, r.output

    r = cli_runner.invoke(main, [*cfg, "status"])
    assert r.exit_code == 0, r.output

    assert _files_with_hash(catalog_path) >= 1

    # status should surface the drive slug and a byte count.
    assert SLUG in r.output
    assert any(ch.isdigit() for ch in r.output)
