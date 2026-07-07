"""``reject`` verb — Gate-1 skip-manifest rejection (§8.6.1, D2-18).

Interface-first stub: the fixed ``run(config_path, selector) -> list[str]``
contract is landed here for ``cli.py`` and downstream plans. The body is filled by
plan 02-10; until then it exits cleanly as not-yet-implemented.
"""

from __future__ import annotations

import click


def run(config_path: str | None, selector: str) -> list[str]:
    """Reject a directory node's skip decision (retain it), cascading (filled by 02-10)."""
    raise click.ClickException("reject is not yet implemented (Phase 2)")
