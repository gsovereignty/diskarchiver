"""FR-D5 SMART-prefail gate regression tests (gap #3).

Two levels of proof that the prefail gate is real, not just a tri-state unit:

* **Test A — device-node wiring (macOS adapter):** ``resolve_device_node`` resolves
  a ``/Volumes/...`` mount to the backing ``/dev/disk*`` whole-disk node via a
  READ-ONLY ``diskutil info -plist`` call, and it is THAT node — never the mount
  path — that reaches ``smartctl``. This is the exact bug: a mount path was being
  passed to ``smartctl``, so every ``-d`` probe failed and the tri-state always
  collapsed to ``unavailable``, making a real prefail unobservable on macOS.

* **Test B — end-to-end gate through attach (CLI):** a genuine prefail flags the
  physical device ``suspect``, records ``smart='prefail'`` on the attach session,
  and BLOCKS a subsequent scan without ``--accept-risk`` — proven end to end, not
  only at the ``HealthMonitor``/``smart_blocks_scan`` unit level.
"""

from __future__ import annotations

import contextlib
import json
import os
import plistlib
import sqlite3
import types

from diskarchiver.cli import main
from diskarchiver.platform.base import SMART_PREFAIL, SMART_UNAVAILABLE
from diskarchiver.platform.macos import MacOSPlatform

# ── Test A: device-node wiring at the macOS-adapter level ──────────────────────

_PREFAIL_SMART_JSON = json.dumps({"smart_status": {"passed": False}})


def _fake_subprocess_run(captured: list[list[str]], *, plist_bytes: bytes):
    """Return a fake ``subprocess.run`` routing diskutil→plist, smartctl→prefail JSON.

    Records every argv into ``captured`` so the test can assert exactly what device
    string ``smartctl`` was invoked with.
    """

    def _run(argv, **kwargs):
        captured.append(list(argv))
        if argv[0] == "diskutil":
            return types.SimpleNamespace(stdout=plist_bytes, stderr=b"", returncode=0)
        if argv[0] == "smartctl":
            return types.SimpleNamespace(stdout=_PREFAIL_SMART_JSON, stderr="", returncode=0)
        return types.SimpleNamespace(stdout=b"", stderr=b"", returncode=0)

    return _run


def test_resolved_dev_node_not_mount_path_reaches_smartctl(monkeypatch):
    # diskutil reports the backing whole-disk (disk4) for a slice-mounted volume.
    plist = plistlib.dumps({"ParentWholeDisk": "disk4", "DeviceNode": "/dev/disk4s1"})
    captured: list[list[str]] = []
    monkeypatch.setattr(
        "diskarchiver.platform.macos.subprocess.run",
        _fake_subprocess_run(captured, plist_bytes=plist),
    )
    # smartctl is "present" so we prove wiring, not absence.
    monkeypatch.setattr(
        "diskarchiver.platform.macos.shutil.which", lambda name: f"/usr/local/bin/{name}"
    )

    platform = MacOSPlatform()

    # (a) the mount resolves to the whole-disk /dev node (not the /Volumes path).
    node = platform.resolve_device_node("/Volumes/TEST")
    assert node == "/dev/disk4"

    # (b) driving the resolved node through query_smart maps passed:false → PREFAIL.
    result = platform.query_smart(node)
    assert result.status == SMART_PREFAIL

    # (c) THE BUG: the argv smartctl was invoked with must carry a /dev/disk* node
    #     and must NOT contain the /Volumes/... mount path.
    smartctl_calls = [argv for argv in captured if argv[0] == "smartctl"]
    assert smartctl_calls, "smartctl was never invoked"
    for argv in smartctl_calls:
        assert any(a.startswith("/dev/disk") for a in argv), argv
        assert "/Volumes/TEST" not in argv, argv


def test_unresolvable_node_is_none_and_query_smart_is_unavailable(monkeypatch):
    # A plist with NO whole-disk key (neither ParentWholeDisk nor DeviceNode).
    plist = plistlib.dumps({"VolumeName": "TEST-USB"})
    captured: list[list[str]] = []
    monkeypatch.setattr(
        "diskarchiver.platform.macos.subprocess.run",
        _fake_subprocess_run(captured, plist_bytes=plist),
    )
    monkeypatch.setattr(
        "diskarchiver.platform.macos.shutil.which", lambda name: f"/usr/local/bin/{name}"
    )

    platform = MacOSPlatform()

    # resolve_device_node returns None when no backing node can be found.
    assert platform.resolve_device_node("/Volumes/TEST") is None
    # query_smart(None) short-circuits to 'unavailable' (fail-safe, never healthy);
    # smartctl is NEVER invoked with a None/falsy device.
    result = platform.query_smart(None)
    assert result.status == SMART_UNAVAILABLE
    assert not [argv for argv in captured if argv[0] == "smartctl"]


def test_non_dev_node_is_rejected_by_validation(monkeypatch):
    # A plist whose keys resolve to a value NOT under /dev/ (injection guard T-10-01)
    # must be rejected → None → unavailable.
    plist = plistlib.dumps({"DeviceNode": "/Volumes/TEST; rm -rf /"})
    captured: list[list[str]] = []
    monkeypatch.setattr(
        "diskarchiver.platform.macos.subprocess.run",
        _fake_subprocess_run(captured, plist_bytes=plist),
    )
    platform = MacOSPlatform()
    assert platform.resolve_device_node("/Volumes/TEST") is None


# ── Test B: end-to-end prefail gate through attach + scan (CLI) ────────────────


def _cfg(tmp_path):
    catalog = tmp_path / "catalog.sqlite"
    config = tmp_path / "diskarchiver.toml"
    config.write_text(f'catalog_path = "{catalog}"\n')
    return catalog, config


def _prefail_platform():
    """A duck-typed Platform whose SMART verdict is a genuine PREFAIL.

    Mirrors the conftest ``fake_platform`` shape but reports ``prefail`` and
    resolves a ``/dev/disk9`` backing node, so the end-to-end attach→scan gate
    can be exercised without real hardware.
    """
    return types.SimpleNamespace(
        volume_identity=lambda mount: types.SimpleNamespace(
            uuid="FAKE-UUID-0000-0000",
            hw_serial="FAKESERIAL123",
            fs_type="apfs",
            capacity_bytes=64 * 1024 * 1024 * 1024,
            free_bytes=32 * 1024 * 1024 * 1024,
            label="TEST-USB",
            media_kind="flash",
        ),
        resolve_device_node=lambda mount: "/dev/disk9",
        query_smart=lambda device: types.SimpleNamespace(
            status="prefail", device_type="sat"
        ),
        mount_source_readonly=lambda vol: types.SimpleNamespace(
            mechanism="none", scope="advisory", enforced_by="code-only"
        ),
        read_birthtime=lambda path: "2020-01-01T00:00:00Z",
        inhibit_sleep=lambda: contextlib.nullcontext(),
    )


def _install(monkeypatch, platform):
    monkeypatch.setattr(
        "diskarchiver.platform.get_platform", lambda: platform, raising=False
    )


def _register(cli_runner, config, src, slug):
    return cli_runner.invoke(
        main, ["--config", os.fspath(config), "register", src, f"desc {slug}", "--slug", slug]
    )


def test_prefail_flags_suspect_and_blocks_scan_end_to_end(
    tmp_path, cli_runner, synthetic_tree, monkeypatch
):
    _install(monkeypatch, _prefail_platform())
    catalog, config = _cfg(tmp_path)
    src = os.fspath(synthetic_tree)
    assert _register(cli_runner, config, src, "dying").exit_code == 0

    # (a) attach succeeds but warns prominently about PREFAIL.
    r = cli_runner.invoke(
        main, ["--config", os.fspath(config), "attach", src, "--confirm", "dying"]
    )
    assert r.exit_code == 0, r.output
    assert "PREFAIL" in r.output

    conn = sqlite3.connect(os.fspath(catalog))
    try:
        # (b) the physical device is flagged suspect.
        (health,) = conn.execute(
            "SELECT d.health FROM devices d "
            "JOIN drives dr ON dr.device_id = d.id WHERE dr.slug='dying'"
        ).fetchone()
        assert health == "suspect"
        # (c) the attach event records smart='prefail'.
        (detail,) = conn.execute(
            "SELECT detail FROM events WHERE kind='attach' AND subject='dying' "
            "ORDER BY id DESC LIMIT 1"
        ).fetchone()
        assert json.loads(detail)["smart"] == "prefail"
    finally:
        conn.close()

    # (d) scan WITHOUT --accept-risk refuses (the gate fires end-to-end).
    r = cli_runner.invoke(main, ["--config", os.fspath(config), "scan", "dying"])
    assert r.exit_code != 0
    assert "prefail" in r.output.lower()


def test_accept_risk_waives_the_prefail_gate(
    tmp_path, cli_runner, synthetic_tree, monkeypatch
):
    _install(monkeypatch, _prefail_platform())
    catalog, config = _cfg(tmp_path)
    src = os.fspath(synthetic_tree)
    assert _register(cli_runner, config, src, "dying2").exit_code == 0

    # A control re-attach WITH --accept-risk waives the session gate.
    r = cli_runner.invoke(
        main,
        ["--config", os.fspath(config), "attach", src, "--confirm", "dying2", "--accept-risk"],
    )
    assert r.exit_code == 0, r.output

    # The scan now proceeds past the SMART gate (it may complete or halt on the
    # read-error monitor, but it must NOT be blocked by the prefail gate).
    r = cli_runner.invoke(main, ["--config", os.fspath(config), "scan", "dying2"])
    assert r.exit_code == 0, r.output
    assert "blocked" not in r.output.lower()
