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


# NOTE (02-08): ``preflight-dest`` is intentionally omitted here — plan 02-08 filled
# its ``run()`` body, so it is no longer a not-yet-implemented stub. It remains
# asserted in ``--help`` above. Its ``cli.py`` delegator still passes no ``dest``
# (SPEC §11 shows a config-derived destination and ``config.Config`` has no
# ``destination`` field yet); wiring the CLI to supply ``dest`` is a follow-up that
# lands with the config.destination field. ``run(config_path, dest, json_output)``
# is fully exercised by tests/integration/test_preflight_dest.py.
#
# NOTE (02-11): ``snapshot`` is likewise omitted — plan 02-11 filled its ``run()``
# body (FR-I6/NFR-5 crash-safe catalog snapshot), so it is no longer a
# not-yet-implemented stub. It remains asserted in ``--help`` above. The ``cli.py``
# delegator passes the positional argument through as the runtime destination
# directory (DD-9/NFR-10 — a plain mounted dir, not a config key); invoking
# ``snapshot`` with no destination now raises a clean ClickException rather than the
# stub message. ``run(config_path, dest, keep)`` is fully exercised by
# tests/unit/test_snapshot.py.
@pytest.mark.parametrize(
    ("argv", "verb"),
    [
        (["capture", "s"], "capture"),
        (["ingest"], "ingest"),
        (["dupes"], "dupes"),
        (["report"], "report"),
        (["approve", "sel"], "approve"),
        (["reject", "sel"], "reject"),
    ],
)
def test_each_stub_resolves_and_reports_not_implemented(argv: list[str], verb: str) -> None:
    result = CliRunner().invoke(main, argv)
    assert result.exit_code != 0
    assert "not yet implemented" in result.output
