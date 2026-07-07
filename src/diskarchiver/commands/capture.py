"""``capture`` verb — fused scan+stage into the CAS (D2-10/D2-12, §11.2.4).

Interface-first stub: the fixed ``run(config_path, slug) -> list[str]`` contract
is landed here so ``cli.py`` and downstream plans can wire against it. The body is
filled by plan 02-12; until then it exits cleanly as not-yet-implemented.
"""

from __future__ import annotations

import click


def run(config_path: str | None, slug: str) -> list[str]:
    """Fused hash+catalog+CAS-tee pass over one bound drive (filled by 02-12)."""
    raise click.ClickException("capture is not yet implemented (Phase 2)")
