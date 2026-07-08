"""End-to-end acceptance for scan-time path exclusion (G1 / R3 / R4 / R6).

The acceptance command is
``diskarchiver scan <slug> --exclude '.bitcoin' --exclude '*.dmg'``. This module
drives the real CLI (register -> attach -> scan) with ONE exclude sourced from
``[scan] exclude = ['.bitcoin']`` in the config TOML and ANOTHER passed as
``--exclude '*.dmg'`` on the command line, proving CLI patterns EXTEND config.

It then asserts from the committed catalog (read-only) that:
  * every file under ``.bitcoin/`` is unhashed with ``excluded_reason='config'``;
  * ``installer.dmg`` is unhashed with ``excluded_reason='user-requested'``;
  * the ``.bitcoinX`` decoy and the ``keep_*.txt`` files ARE hashed (no false
    partial-name match) with ``excluded_reason IS NULL``;
  * the G1 completeness balance holds over the generation
    (hashed + errored + excluded == enumerated);
  * ``status <slug> --json`` reports the excluded count.

A second test proves STRUCTURALLY (a counting ``hash_fn`` spy at the ``scan_drive``
layer) that an excluded file's bytes are NEVER opened/hashed — the hash function is
never invoked for a matched path.
"""

from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

from click.testing import CliRunner

from diskarchiver.catalog.writer import CatalogWriter
from diskarchiver.cli import main
from diskarchiver.scan import exclude as exclude_mod
from diskarchiver.scan import pipeline


def _install_fake_platform(monkeypatch, fake_platform) -> None:
    monkeypatch.setattr(
        "diskarchiver.platform.get_platform", lambda: fake_platform, raising=False
    )


def _query(catalog: Path, sql: str, params=()):
    conn = sqlite3.connect(f"file:{catalog}?mode=ro", uri=True)
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def _build_source(root: Path) -> None:
    """A tree exercising subtree exclusion, filename-glob, and the decoy guard."""
    root.mkdir()
    for i in range(3):
        (root / f"keep_{i}.txt").write_bytes(f"keep content {i}\n".encode())
    # .bitcoin/ subtree — excluded by the [scan].exclude config pattern.
    bitcoin = root / ".bitcoin"
    (bitcoin / "keys").mkdir(parents=True)
    (bitcoin / "wallet.dat").write_bytes(b"secret wallet\n")
    (bitcoin / "keys" / "seed.dat").write_bytes(b"secret seed\n")
    # A top-level *.dmg — excluded by the CLI --exclude '*.dmg' glob.
    (root / "installer.dmg").write_bytes(b"disk image bytes\n")
    # A decoy that MUST NOT be caught by the ".bitcoin" subtree rule.
    (root / ".bitcoinX").mkdir()
    (root / ".bitcoinX" / "note.txt").write_bytes(b"not excluded\n")


def test_scan_exclude_end_to_end(tmp_path, cli_runner: CliRunner, fake_platform, monkeypatch):
    src = tmp_path / "src"
    _build_source(src)

    catalog = tmp_path / "catalog.sqlite"
    config = tmp_path / "diskarchiver.toml"
    # [scan].exclude carries '.bitcoin'; the CLI adds '*.dmg' (extends, not replaces).
    config.write_text(
        f'catalog_path = "{catalog}"\n\n'
        '[pipeline]\nbatch_rows = 2\nbatch_seconds = 0.05\n\n'
        "[scan]\nexclude = ['.bitcoin']\n"
    )

    _install_fake_platform(monkeypatch, fake_platform)
    cfg = ["--config", os.fspath(config)]

    assert (
        cli_runner.invoke(
            main, [*cfg, "register", os.fspath(src), "exclude usb", "--slug", "xcl"]
        ).exit_code
        == 0
    )
    assert (
        cli_runner.invoke(main, [*cfg, "attach", os.fspath(src), "--confirm", "xcl"]).exit_code
        == 0
    )

    r = cli_runner.invoke(main, [*cfg, "scan", "xcl", "--exclude", "*.dmg"])
    assert r.exit_code == 0, r.output
    # The summary line surfaces the excluded count (R4): 3 = wallet + seed + dmg.
    assert "3 excluded" in r.output, r.output

    (drive_id,) = _query(catalog, "SELECT id FROM drives WHERE slug='xcl'")[0]
    (scan_id,) = _query(catalog, "SELECT id FROM scans WHERE drive_id=?", (drive_id,))[0]

    def _row(path: str):
        return _query(
            catalog,
            "SELECT hash, excluded_reason FROM files WHERE drive_id=? AND path=?",
            (drive_id, path),
        )[0]

    # (a) every .bitcoin/** file is unhashed + reason 'config'.
    for path in (".bitcoin/wallet.dat", ".bitcoin/keys/seed.dat"):
        h, reason = _row(path)
        assert h is None, path
        assert reason == "config", path

    # (b) installer.dmg is unhashed + reason 'user-requested' (CLI pattern).
    h, reason = _row("installer.dmg")
    assert h is None
    assert reason == "user-requested"

    # (c) the decoy and the keep_*.txt are hashed with no exclusion (no false match).
    for path in (".bitcoinX/note.txt", "keep_0.txt", "keep_1.txt", "keep_2.txt"):
        h, reason = _row(path)
        assert h is not None, path
        assert reason is None, path

    # (d) G1 completeness balance over the generation: every enumerated regular
    #     file is exactly one of hashed / errored / excluded (symlinks are the
    #     only non-regular rows and there are none here, so the three partitions
    #     sum to the total regular-file count).
    (hashed, errored, excluded, total) = _query(
        catalog,
        "SELECT COUNT(*) FILTER (WHERE hash IS NOT NULL), "
        "COUNT(*) FILTER (WHERE error IS NOT NULL), "
        "COUNT(*) FILTER (WHERE excluded_reason IS NOT NULL), "
        "COUNT(*) "
        "FROM files WHERE drive_id=? AND scan_id=?",
        (drive_id, scan_id),
    )[0]
    assert excluded == 3
    assert hashed + errored + excluded == total

    # status <slug> --json reports the excluded count (R4).
    sr = cli_runner.invoke(main, [*cfg, "status", "xcl", "--json"])
    assert sr.exit_code == 0, sr.output
    view = json.loads(sr.output)
    assert view["excluded"] == 3
    assert view["excluded"] == excluded


def _seed_drive(conn: sqlite3.Connection) -> tuple[int, int]:
    now = "2026-07-08T00:00:00Z"
    device_id = conn.execute(
        "INSERT INTO devices (slug, physical_desc, created_at, updated_at) VALUES (?,?,?,?)",
        ("dxcl", "exclude test device", now, now),
    ).lastrowid
    drive_id = conn.execute(
        "INSERT INTO drives (device_id, slug, media_kind, created_at, updated_at) "
        "VALUES (?,?,?,?,?)",
        (device_id, "dxcla", "flash", now, now),
    ).lastrowid
    scan_id = conn.execute(
        "INSERT INTO scans (drive_id, started_at, status, tool_version) VALUES (?,?,?,?)",
        (drive_id, now, "running", "0.1.0"),
    ).lastrowid
    conn.commit()
    return drive_id, scan_id


def test_excluded_files_are_never_read(tmp_catalog, tmp_path, fake_platform):
    """A counting hash_fn spy proves excluded paths are never opened/hashed."""
    src = tmp_path / "src"
    _build_source(src)
    drive_id, scan_id = _seed_drive(tmp_catalog)

    hashed_abs: list[str] = []

    def _spy_hash(abs_path: str, size: int, cutoff: int) -> bytes:
        hashed_abs.append(os.path.realpath(abs_path))
        return b"\x00" * 32  # a fixed, valid-shape BLAKE3-256 digest

    matcher = exclude_mod.compile_excludes(
        cli_patterns=["*.dmg"], config_patterns=[".bitcoin"]
    )

    writer = CatalogWriter(tmp_catalog, batch_rows=10, batch_seconds=0.05)
    writer.start()
    stats = pipeline.scan_drive(
        writer,
        drive_id=drive_id,
        scan_id=scan_id,
        root=os.fspath(src),
        platform=fake_platform,
        hash_fn=_spy_hash,
        exclude=matcher,
    )
    writer.close()

    assert stats.excluded == 3  # wallet.dat + seed.dat + installer.dmg

    # The spy was NEVER called for any excluded file's bytes.
    excluded_abs = {
        os.path.realpath(src / ".bitcoin" / "wallet.dat"),
        os.path.realpath(src / ".bitcoin" / "keys" / "seed.dat"),
        os.path.realpath(src / "installer.dmg"),
    }
    assert excluded_abs.isdisjoint(hashed_abs)
    # ...but the non-excluded files WERE hashed (decoy included — no false match).
    assert os.path.realpath(src / ".bitcoinX" / "note.txt") in hashed_abs
    for i in range(3):
        assert os.path.realpath(src / f"keep_{i}.txt") in hashed_abs
