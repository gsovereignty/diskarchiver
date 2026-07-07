"""``report`` verb — per-drive novelty + accounting report (FR-Q3).

Interface-first stub: the fixed ``run(config_path, json_output) -> list[str]``
contract is landed here for ``cli.py`` and downstream plans. The body is filled by
plan 02-14; until then it exits cleanly as not-yet-implemented.
"""

from __future__ import annotations

import click


def run(config_path: str | None, json_output: bool) -> list[str]:
    """Report per-drive novelty and same-content/same-name views (filled by 02-14)."""
    raise click.ClickException("report is not yet implemented (Phase 2)")
