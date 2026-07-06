"""``attach`` integration tests (FR-D3 / FR-D3a / B1).

Exercises the mandatory-human-identification flow end to end:
  * ``--confirm`` scripted bind persists the binding + audits the decision;
  * the interactive **confirm / correct / new** branches (D-02);
  * an identity contradiction BLOCKS and leaves the existing binding UNCHANGED;
  * ``scan`` resolves its target from the persisted binding, and refuses without
    one (T-02-02 / T-03-02).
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


def _register(cli_runner, config, src, slug):
    return cli_runner.invoke(
        main, ["--config", os.fspath(config), "register", src, f"desc {slug}", "--slug", slug]
    )


def _drive_row(catalog, slug, cols):
    conn = sqlite3.connect(os.fspath(catalog))
    try:
        return conn.execute(
            f"SELECT {cols} FROM drives WHERE slug=?", (slug,)
        ).fetchone()
    finally:
        conn.close()


def _events(catalog, kind):
    conn = sqlite3.connect(os.fspath(catalog))
    try:
        return conn.execute(
            "SELECT subject, detail FROM events WHERE kind=?", (kind,)
        ).fetchall()
    finally:
        conn.close()


# ── --confirm scripted bind ───────────────────────────────────────────────────


def test_attach_confirm_persists_binding_and_audits_decision(
    tmp_path, cli_runner, synthetic_tree, fake_platform, monkeypatch
):
    _install(monkeypatch, fake_platform)
    catalog, config = _cfg(tmp_path)
    src = os.fspath(synthetic_tree)
    assert _register(cli_runner, config, src, "usb-a").exit_code == 0

    r = cli_runner.invoke(
        main, ["--config", os.fspath(config), "attach", src, "--confirm", "usb-a"]
    )
    assert r.exit_code == 0, r.output

    mount_point, attached_at = _drive_row(catalog, "usb-a", "mount_point, attached_at")
    assert mount_point == src
    assert attached_at

    (subject, detail) = _events(catalog, "attach")[0]
    assert subject == "usb-a"
    import json

    parsed = json.loads(detail)
    assert parsed["enforced_by"] in {"readonly", "code-only", "os-mount"}
    assert parsed["decision"] == "confirm"


# ── interactive confirm / correct / new ───────────────────────────────────────


def test_attach_interactive_confirm_binds_proposed_match(
    tmp_path, cli_runner, synthetic_tree, fake_platform, monkeypatch
):
    _install(monkeypatch, fake_platform)
    catalog, config = _cfg(tmp_path)
    src = os.fspath(synthetic_tree)
    assert _register(cli_runner, config, src, "usb-conf").exit_code == 0

    # Empty line accepts the default choice (confirm) on the proposed match.
    r = cli_runner.invoke(
        main, ["--config", os.fspath(config), "attach", src], input="confirm\n"
    )
    assert r.exit_code == 0, r.output
    assert "Proposed match" in r.output
    (mount_point,) = _drive_row(catalog, "usb-conf", "mount_point")
    assert mount_point == src


def test_attach_interactive_correct_binds_a_different_drive(
    tmp_path, cli_runner, synthetic_tree, fake_platform, monkeypatch
):
    _install(monkeypatch, fake_platform)
    catalog, config = _cfg(tmp_path)
    src = os.fspath(synthetic_tree)
    assert _register(cli_runner, config, src, "prop-a").exit_code == 0
    assert _register(cli_runner, config, src, "actual-b").exit_code == 0

    # Proposal is prop-a (first UUID match); the human CORRECTS to actual-b.
    r = cli_runner.invoke(
        main,
        ["--config", os.fspath(config), "attach", src],
        input="correct\nactual-b\n",
    )
    assert r.exit_code == 0, r.output
    assert _drive_row(catalog, "actual-b", "mount_point")[0] == src
    # The proposed drive was NOT bound.
    assert _drive_row(catalog, "prop-a", "mount_point")[0] is None


def test_attach_interactive_new_registers_and_binds(
    tmp_path, cli_runner, synthetic_tree, fake_platform, monkeypatch
):
    _install(monkeypatch, fake_platform)
    catalog, config = _cfg(tmp_path)
    src = os.fspath(synthetic_tree)
    # Empty catalog → no proposal → choose "new", supply description + slug.
    r = cli_runner.invoke(
        main,
        ["--config", os.fspath(config), "attach", src],
        input="new\nblack usb 16gb\nfresh-usb\n",
    )
    assert r.exit_code == 0, r.output
    assert _drive_row(catalog, "fresh-usb", "mount_point")[0] == src
    conn = sqlite3.connect(os.fspath(catalog))
    try:
        (desc,) = conn.execute(
            "SELECT physical_desc FROM devices WHERE slug='fresh-usb'"
        ).fetchone()
    finally:
        conn.close()
    assert desc == "black usb 16gb"


# ── contradiction blocks and preserves the binding (FR-D3a) ────────────────────


def test_attach_contradiction_blocks_and_preserves_binding(
    tmp_path, cli_runner, synthetic_tree, fake_platform, monkeypatch
):
    _install(monkeypatch, fake_platform)
    catalog, config = _cfg(tmp_path)
    src = os.fspath(synthetic_tree)
    assert _register(cli_runner, config, src, "swapped").exit_code == 0

    # Simulate a prior confirmed binding recorded against a DIFFERENT UUID
    # (the drive has since been reformatted / swapped).
    conn = sqlite3.connect(os.fspath(catalog))
    try:
        conn.execute(
            "UPDATE drives SET mount_point='/prev/mount', volume_uuid='OLD-UUID-XYZ' "
            "WHERE slug='swapped'"
        )
        conn.commit()
    finally:
        conn.close()

    r = cli_runner.invoke(
        main, ["--config", os.fspath(config), "attach", src, "--confirm", "swapped"]
    )
    assert r.exit_code != 0
    assert "BLOCKED" in r.output or "contradiction" in r.output.lower()

    # The existing binding must be UNCHANGED (never overwritten on contradiction).
    (mount_point,) = _drive_row(catalog, "swapped", "mount_point")
    assert mount_point == "/prev/mount"
    # A blocked attempt is audited.
    assert _events(catalog, "attach-blocked")


# ── scan resolves from / refuses without the persisted binding ─────────────────


def test_scan_resolves_from_persisted_binding(
    tmp_path, cli_runner, synthetic_tree, fake_platform, monkeypatch
):
    _install(monkeypatch, fake_platform)
    catalog, config = _cfg(tmp_path)
    src = os.fspath(synthetic_tree)
    assert _register(cli_runner, config, src, "scan-me").exit_code == 0
    assert cli_runner.invoke(
        main, ["--config", os.fspath(config), "attach", src, "--confirm", "scan-me"]
    ).exit_code == 0

    r = cli_runner.invoke(main, ["--config", os.fspath(config), "scan", "scan-me"])
    assert r.exit_code == 0, r.output

    conn = sqlite3.connect(os.fspath(catalog))
    try:
        (count,) = conn.execute("SELECT count(*) FROM files WHERE hash IS NOT NULL").fetchone()
    finally:
        conn.close()
    assert count >= 1


def test_scan_refuses_without_confirmed_binding(
    tmp_path, cli_runner, synthetic_tree, fake_platform, monkeypatch
):
    _install(monkeypatch, fake_platform)
    catalog, config = _cfg(tmp_path)
    src = os.fspath(synthetic_tree)
    assert _register(cli_runner, config, src, "no-bind").exit_code == 0

    # No attach → no confirmed binding → scan must refuse.
    r = cli_runner.invoke(main, ["--config", os.fspath(config), "scan", "no-bind"])
    assert r.exit_code != 0
    assert "no confirmed attachment" in r.output.lower()
