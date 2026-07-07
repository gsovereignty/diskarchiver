"""CLI verb-surface tests (Plan 02-02, §11).

The 8 new Phase-2 verbs are registered in ``cli.py`` as lazy delegators backed by
interface-first stubs (later plans fill the ``run()`` bodies against this fixed
contract). These tests assert the verb surface exists and that a stub resolves
through its lazy delegator to a clean not-yet-implemented exit — proving the wiring
without depending on any downstream implementation.
"""

from __future__ import annotations

import json
import os

import pytest
from click.testing import CliRunner

from diskarchiver.catalog import db, migrations
from diskarchiver.cli import main
from diskarchiver.platform.base import DestinationCapabilities

_NEW_VERBS = [
    "capture",
    "ingest",
    "preflight-dest",
    "dupes",
    "report",
    "approve",
    "reject",
    "snapshot",
]

_M0_VERBS = ["register", "attach", "scan", "status"]


def test_help_lists_all_new_verbs() -> None:
    result = CliRunner().invoke(main, ["--help"])
    assert result.exit_code == 0
    for verb in _NEW_VERBS:
        assert verb in result.output, f"{verb} missing from --help"


def test_help_still_lists_m0_verbs() -> None:
    result = CliRunner().invoke(main, ["--help"])
    assert result.exit_code == 0
    for verb in _M0_VERBS:
        assert verb in result.output, f"M0 verb {verb} regressed out of --help"


def test_ingest_no_slug_no_pending_exits_cleanly() -> None:
    # ``ingest`` (02-13) is implemented: invoked with neither a slug nor --pending it
    # must resolve through its delegator and exit cleanly (non-zero) with a clean
    # ClickException asking for a slug — never a raw traceback, never the old stub.
    result = CliRunner().invoke(main, ["ingest"])
    assert result.exit_code != 0
    assert "not yet implemented" not in result.output
    assert "ingest requires a <slug>" in result.output


# NOTE (02-08): ``preflight-dest``'s ``run()`` body was filled by plan 02-08 and its
# ``cli.py`` delegator is now wired to resolve ``dest`` from ``config.destination``
# (the field landed in 02-12). End-to-end invocation is asserted below by
# ``test_preflight_dest_invokes_end_to_end`` /
# ``test_preflight_dest_no_destination_configured``; full capability-verdict behavior
# lives in tests/integration/test_preflight_dest.py.
#
# NOTE (02-11): ``snapshot`` is likewise omitted — plan 02-11 filled its ``run()``
# body (FR-I6/NFR-5 crash-safe catalog snapshot), so it is no longer a
# not-yet-implemented stub. It remains asserted in ``--help`` above. The ``cli.py``
# delegator passes the positional argument through as the runtime destination
# directory (DD-9/NFR-10 — a plain mounted dir, not a config key); invoking
# ``snapshot`` with no destination now raises a clean ClickException rather than the
# stub message. ``run(config_path, dest, keep)`` is fully exercised by
# tests/unit/test_snapshot.py.
# NOTE (02-14): ``dupes`` and ``report`` ``run()`` bodies were filled by plan 02-14
# (FR-Q1/Q2/Q3). ``dupes`` is CLI-wired ``run(config, json_output)``. ``report`` takes a
# ``kind`` argument ``run(config, kind, json_output)`` and its ``cli.py`` delegator now
# passes ``kind`` through as a positional argument — proven end-to-end below by
# ``test_report_invokes_end_to_end`` / ``test_report_unknown_kind_exits_cleanly``. Full
# report content lives in tests/unit/test_dedup_reports.py.
#
# NOTE (02-10): ``approve`` and ``reject`` are likewise omitted — plan 02-10 filled both
# ``run()`` bodies (Gate-1 skip-manifest approve/reject/defer, D2-18/§8.6.1), so neither
# is a not-yet-implemented stub any longer. Both remain asserted in ``--help`` above and
# are exercised end-to-end by tests/integration/test_gate1_approval.py. The 02-02
# ``cli.py`` delegators pass a single ``selector`` positional (``<slug>[:<dir>]``); the
# ``--defer`` / ``--all`` verdict flags are keyword args on ``approve.run`` not yet wired
# into ``cli.py`` (a follow-up owned by cli.py, which 02-10 does not modify).
#
# NOTE (02-12): ``capture`` is likewise omitted — plan 02-12 filled its ``run()``
# body (fused scan+hash+tee+disposition, D2-10/D2-12/§11.2.4), so it is no longer a
# not-yet-implemented stub. It remains asserted in ``--help`` above and is exercised
# by tests/integration/test_capture_command.py. The ``cli.py`` delegator passes
# ``run(config_path, slug)`` unchanged; the destination is resolved from the new
# ``config.destination`` field (02-12 does not modify cli.py).
#
# NOTE (02-13): ``ingest`` is likewise omitted — plan 02-13 filled its ``run()`` body
# (separate disposition-gated CAS staging + Gate-1 approval + FR-I5 ``--pending``,
# D2-13/D2-14/D2-21), so it is no longer a not-yet-implemented stub. It remains
# asserted in ``--help`` above and its clean no-slug/no-pending refusal is proven by
# ``test_ingest_no_slug_no_pending_exits_cleanly``; the full behavior is exercised by
# tests/integration/test_ingest.py + tests/chaos/test_ingest_resume.py. Every Phase-2
# verb stub is now implemented, so the not-yet-implemented parametrization is retired.


# ── End-to-end delegator wiring (regression guards, not just --help) ─────────────
#
# These invoke the verbs through the real click delegator so a signature mismatch in
# ``cli.py`` (the class of bug that shipped: ``report`` never passing ``kind`` and
# ``preflight-dest`` never resolving ``dest``) is a hard test failure, not a runtime
# crash. ``--help`` alone can never catch a bad ``impl.run(...)`` call.


def _write_config(tmp_path, *, destination: str | None = None) -> str:
    """Write a diskarchiver.toml into ``tmp_path`` and return its path."""
    catalog = tmp_path / "catalog.sqlite"
    lines = [f'catalog_path = "{catalog.as_posix()}"']
    if destination is not None:
        lines.append(f'destination = "{destination}"')
    cfg_path = tmp_path / "diskarchiver.toml"
    cfg_path.write_text("\n".join(lines) + "\n")
    # Materialize the catalog so read-only report paths have a migrated DB to open.
    conn = db.connect(os.fspath(catalog))
    migrations.apply(conn)
    conn.close()
    return os.fspath(cfg_path)


def _healthy_caps() -> DestinationCapabilities:
    return DestinationCapabilities(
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


class _FakePlatform:
    def probe_destination(self, dest_root):  # noqa: ARG002 - verdict is knob-driven
        return _healthy_caps()


def test_preflight_dest_invokes_end_to_end(tmp_path, monkeypatch) -> None:
    # Regression: the delegator must resolve ``dest`` from ``config.destination`` and
    # pass ``run(config_path, dest, json_output)``. Previously it called
    # ``run(config_path, json_output)`` — a crash the --help test could never catch.
    dest = tmp_path / "dest"
    dest.mkdir()
    cfg = _write_config(tmp_path, destination=os.fspath(dest))
    monkeypatch.setattr(
        "diskarchiver.commands.resolve_platform", lambda: _FakePlatform()
    )

    result = CliRunner().invoke(main, ["--config", cfg, "preflight-dest", "--json"])
    assert result.exit_code == 0, result.output
    detail = json.loads(result.output.strip().splitlines()[-1])
    assert detail["verdict"] == "pass"
    assert detail["same_filesystem"] is True


def test_preflight_dest_no_destination_configured(tmp_path) -> None:
    # No ``destination`` in config → a clean ClickException, never a traceback.
    cfg = _write_config(tmp_path, destination=None)
    result = CliRunner().invoke(main, ["--config", cfg, "preflight-dest"])
    assert result.exit_code != 0
    assert "no destination configured" in result.output
    assert "Traceback" not in result.output


@pytest.mark.parametrize("kind", ["objects", "locations", "same-content", "same-name"])
def test_report_invokes_end_to_end(tmp_path, kind) -> None:
    # Regression: the delegator must pass ``kind`` through as a positional argument.
    # Previously it called ``run(config_path, json_output)`` with no ``kind`` — a crash.
    cfg = _write_config(tmp_path)
    result = CliRunner().invoke(main, ["--config", cfg, "report", kind, "--json"])
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output.strip().splitlines()[-1])
    assert payload["kind"] == kind
    assert payload["rows"] == []  # empty catalog → empty, but wiring proven


def test_report_requires_kind_argument() -> None:
    # ``kind`` is a required positional — omitting it is a clean click usage error.
    result = CliRunner().invoke(main, ["report"])
    assert result.exit_code != 0
    assert "Traceback" not in result.output


def test_report_unknown_kind_exits_cleanly(tmp_path) -> None:
    # An unknown kind flows through to report.run's allow-list guard (T-02-14-04):
    # a clean ClickException, never a traceback.
    cfg = _write_config(tmp_path)
    result = CliRunner().invoke(main, ["--config", cfg, "report", "bogus"])
    assert result.exit_code != 0
    assert "unknown report" in result.output
    assert "Traceback" not in result.output
