"""``estimate`` verb — FR-C8 Tier-2 run estimator + NFR-7 projection (03-06 Task 1).

Read-only, presentation-only (the arithmetic lives in :mod:`diskarchiver.llm.estimate`):
opens a read-only WAL catalog connection, obtains the provider's measured
``tokens_per_sec`` (by probing the config-selected provider, or from an explicit
``--tokens-per-sec`` measured value for pilot planning before a runtime is
installed), projects the Tier-2 remainder's wall-clock against the NFR-7 ceiling,
and either renders the projection (plain table / ``--json``) or, when the run
breaches an FR-C8 hard cap, surfaces a clean refusal as a
:class:`click.ClickException` — a refused run NEVER silently proceeds.

Mirrors the ``dupes`` read-only verb shape (open_catalog RW → close → read via
``db.connect_readonly`` so the report can never mutate the catalog or block the
single writer).
"""

from __future__ import annotations

import json

import click

from .. import llm
from ..catalog import db
from ..llm import estimate as estimate_mod
from ..llm.protocol import Capabilities
from . import open_catalog


def _render(result: dict) -> list[str]:
    """Render the projection as a plain aligned block (M0 terminal-first ethos)."""
    lines: list[str] = []
    lines.append(
        f"Tier-2 run estimate: {result['object_count']} object(s), "
        f"~{result['est_tokens']} projected tokens."
    )
    tps = result["tokens_per_sec"]
    lines.append(
        f"Provider throughput: {tps if tps else 'unknown (provider not probed)'} tokens/s, "
        f"retry-overhead x{result['retry_overhead_factor']}."
    )
    hours = result["projected_wall_clock_hours"]
    if hours is None:
        lines.append(
            "Projected wall-clock: UNKNOWN — provider not probed "
            "(tokens_per_sec=None); NFR-7 cannot be validated."
        )
    else:
        lines.append(
            f"Projected wall-clock: {hours:.2f} h vs the NFR-7 ceiling "
            f"{result['nfr7_ceiling_hours']:.0f} h — "
            f"{'WITHIN' if result['within_nfr7'] else 'OVER'} budget."
        )
    lines.append(
        f"Hard caps (FR-C8): max_objects={result['max_objects']}, "
        f"max_hours={result['max_hours']:.2f}."
    )
    return lines


def run(
    config_path: str | None,
    provider=None,
    *,
    tokens_per_sec: float | None = None,
    json_output: bool = False,
) -> list[str]:
    """Project the Tier-2 run cost and hard-cap an oversized run (FR-C8/NFR-7).

    ``tokens_per_sec`` (when given) is treated as a measured throughput and used
    directly — no live provider needed (pilot planning before a runtime install).
    Otherwise the config-selected provider is probed for it (``provider`` may be
    injected for tests). A refused run raises :class:`click.ClickException`.
    """
    cfg, rw = open_catalog(config_path)
    rw.close()

    if tokens_per_sec is not None:
        # A measured value bypasses the probe (usable before any runtime install).
        capabilities = Capabilities(tokens_per_sec=float(tokens_per_sec))
    else:
        if provider is None:
            try:
                provider = llm.get_provider(cfg)
            except llm.LLMConfigError as exc:
                raise click.ClickException(str(exc)) from exc
        capabilities = provider.probe()

    caps = estimate_mod.run_caps_from_config(cfg)
    conn = db.connect_readonly(cfg.catalog_path)
    try:
        result = estimate_mod.estimate_run(
            conn, capabilities, caps, classify_cfg=cfg.classify
        )
    finally:
        conn.close()

    # A run over a hard cap (or an un-validatable run) never silently proceeds.
    try:
        estimate_mod.enforce_caps(result)
    except estimate_mod.CapExceeded as exc:
        raise click.ClickException(f"Tier-2 run refused (FR-C8): {exc}") from exc

    if json_output:
        return [json.dumps(result)]
    return _render(result)
