"""CLI verb-surface tests (Plan 02-02, §11).

The 8 new Phase-2 verbs are registered in ``cli.py`` as lazy delegators backed by
interface-first stubs (later plans fill the ``run()`` bodies against this fixed
contract). These tests assert the verb surface exists and that a stub resolves
through its lazy delegator to a clean not-yet-implemented exit — proving the wiring
without depending on any downstream implementation.
"""

from __future__ import annotations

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


def test_ingest_no_slug_no_pending_exits_cleanly() -> None:
    # ``ingest`` (02-13) is implemented: invoked with neither a slug nor --pending it
    # must resolve through its delegator and exit cleanly (non-zero) with a clean
    # ClickException asking for a slug — never a raw traceback, never the old stub.
    result = CliRunner().invoke(main, ["ingest"])
    assert result.exit_code != 0
    assert "not yet implemented" not in result.output
    assert "ingest requires a <slug>" in result.output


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
# NOTE (02-14): ``dupes`` and ``report`` are likewise omitted — plan 02-14 filled both
# ``run()`` bodies (FR-Q1/Q2/Q3), so neither is a not-yet-implemented stub any longer.
# Both remain asserted in ``--help`` above and are exercised by
# tests/unit/test_dedup_reports.py. ``dupes`` is fully CLI-wired
# (``run(config, json_output)``). ``report`` takes a ``kind`` argument
# (``run(config, kind, json_output)``); the 02-02 ``cli.py`` ``report`` delegator does
# NOT yet pass a ``kind`` — supplying it from the CLI is a follow-up owned by cli.py
# (02-02). 02-14 does not modify cli.py.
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
