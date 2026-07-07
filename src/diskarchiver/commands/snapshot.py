"""``snapshot`` verb — explicit catalog snapshot (FR-I6, D2-21).

Interface-first stub: the fixed ``run(config_path, slug) -> list[str]`` contract
is landed here for ``cli.py`` and downstream plans. The body is filled by plan
02-11; until then it exits cleanly as not-yet-implemented.
"""

from __future__ import annotations

import click


def run(config_path: str | None, slug: str | None) -> list[str]:
    """Take a safe snapshot of the live-WAL catalog (filled by 02-11)."""
    raise click.ClickException("snapshot is not yet implemented (Phase 2)")
