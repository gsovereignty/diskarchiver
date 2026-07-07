"""``preflight-dest`` verb — destination capability probe (FR-I7, D2-20).

Interface-first stub: the fixed ``run(config_path, json_output) -> list[str]``
contract is landed here for ``cli.py`` and downstream plans. The body is filled by
plan 02-08; until then it exits cleanly as not-yet-implemented.
"""

from __future__ import annotations

import click


def run(config_path: str | None, json_output: bool) -> list[str]:
    """Probe the runtime destination; hard-block the FATAL set (filled by 02-08)."""
    raise click.ClickException("preflight-dest is not yet implemented (Phase 2)")
