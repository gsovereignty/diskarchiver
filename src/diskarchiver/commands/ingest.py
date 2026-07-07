"""``ingest`` verb — separate CAS staging + Gate-1 approval (D2-14, FR-I5).

Interface-first stub: the fixed ``run(config_path, slug, pending) -> list[str]``
contract is landed here for ``cli.py`` and downstream plans. The body is filled by
plan 02-13; until then it exits cleanly as not-yet-implemented.
"""

from __future__ import annotations

import click


def run(config_path: str | None, slug: str | None, pending: bool) -> list[str]:
    """Stage keeps into the CAS; ``--pending`` drains deferred copies (filled by 02-13)."""
    raise click.ClickException("ingest is not yet implemented (Phase 2)")
