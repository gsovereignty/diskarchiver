"""CLI verb-surface tests (Plan 02-02, §11).

The 8 new Phase-2 verbs are registered in ``cli.py`` as lazy delegators backed by
interface-first stubs (later plans fill the ``run()`` bodies against this fixed
contract). These tests assert the verb surface exists and that a stub resolves
through its lazy delegator to a clean not-yet-implemented exit — proving the wiring
without depending on any downstream implementation.
"""

from __future__ import annotations

import pytest
from click.testing import CliRunner

from diskarchiver.cli import main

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


def test_stub_verb_exits_nonzero_not_implemented() -> None:
    # A stub delegator must resolve to its module and exit cleanly (non-zero) with
    # the not-implemented message — never a raw traceback.
    result = CliRunner().invoke(main, ["capture", "some-slug"])
    assert result.exit_code != 0
    assert "not yet implemented" in result.output


@pytest.mark.parametrize(
    ("argv", "verb"),
    [
        (["capture", "s"], "capture"),
        (["ingest"], "ingest"),
        (["preflight-dest"], "preflight-dest"),
        (["dupes"], "dupes"),
        (["report"], "report"),
        (["approve", "sel"], "approve"),
        (["reject", "sel"], "reject"),
        (["snapshot"], "snapshot"),
    ],
)
def test_each_stub_resolves_and_reports_not_implemented(argv: list[str], verb: str) -> None:
    result = CliRunner().invoke(main, argv)
    assert result.exit_code != 0
    assert "not yet implemented" in result.output
