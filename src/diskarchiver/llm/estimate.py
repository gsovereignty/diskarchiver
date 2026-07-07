"""FR-C8 run estimator + hard caps — makes the NFR-7 ceiling a number (03-06 Task 1).

The estimator is pure arithmetic over two probed inputs (RESEARCH Pitfall 1 / D3-06):

  * the Tier-2 object remainder (placement remainder + M1-deferred ambiguous
    trees), read from the catalog exactly the way ``classify/tier2.py`` selects
    it, so the estimate counts what a real run would classify; and
  * the provider's measured ``tokens_per_sec`` (from :meth:`Provider.probe`) —
    without it (``None``) no wall-clock can be projected and the run is refused
    rather than silently proceeding (fail-safe, mirrors the ``Capabilities``
    defaults).

Projection: ``projected_wall_clock_hours`` scales LINEARLY with the object count
(via the char-heuristic token estimate reused from :mod:`diskarchiver.llm.batch`)
and INVERSELY with ``tokens_per_sec``, multiplied by a retry-overhead factor
(D3-05/Q-17: ~2 repair attempts + occasional single-object fallback). The shared
instruction/taxonomy prefix is assumed KV-prefix-cached (OR-6 lever c), so only
the per-object suffix is charged — the estimate is a bounded projection, never an
exact tokenizer count.

Hard caps (FR-C8): a run whose object count exceeds ``max_objects`` OR whose
projection exceeds ``max_hours`` is marked ``refused``; :func:`enforce_caps`
raises :class:`CapExceeded` so the ``estimate`` command can surface it as a clean
refusal. ``within_nfr7`` additionally reports the projection against the fixed
~2-week NFR-7 ceiling regardless of the (pilot-tunable) caps.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from diskarchiver.llm import batch
from diskarchiver.llm.protocol import Capabilities

#: The NFR-7 compute ceiling: ~2 weeks of wall-clock (7 days × 24 h × 2).
NFR7_CEILING_HOURS: float = 336.0

#: Retry-overhead multiplier feeding the projection (D3-05/Q-17: up to ~2 repair
#: re-prompts plus an occasional single-object fallback). A conservative, pilot-
#: tunable default — the pilot measures the real overhead against the chosen model.
DEFAULT_RETRY_OVERHEAD_FACTOR: float = 1.2

#: Default hard object cap: the scale-envelope unique-file ceiling (≤20 M unique,
#: SPEC/CLAUDE). Pilot-tunable via ``[classify].max_objects``.
DEFAULT_MAX_OBJECTS: int = 20_000_000

#: Default hard wall-clock cap = the NFR-7 ceiling. Pilot-tunable via
#: ``[classify].max_hours``.
DEFAULT_MAX_HOURS: float = NFR7_CEILING_HOURS

#: Placement excerpt size charged per placement item in the projection (mirrors
#: the 03-05 ``placement_excerpt_kb`` default; pilot-tunable, Q-8).
DEFAULT_PLACEMENT_EXCERPT_KB: int = 4

_SECONDS_PER_HOUR = 3600.0


@dataclass(frozen=True)
class RunCaps:
    """FR-C8 hard caps + the retry-overhead figure feeding the projection.

    All three are pilot-tunable (D3-06/D3-11); the defaults are conservative
    starting points, not final values.
    """

    max_objects: int = DEFAULT_MAX_OBJECTS
    max_hours: float = DEFAULT_MAX_HOURS
    retry_overhead_factor: float = DEFAULT_RETRY_OVERHEAD_FACTOR


class CapExceeded(Exception):
    """A run breaches an FR-C8 hard cap (or cannot be validated) and must not run."""


def run_caps_from_config(cfg: Any) -> RunCaps:
    """Build :class:`RunCaps` from ``cfg.classify`` (pilot-tunable overrides)."""
    classify_cfg = getattr(cfg, "classify", None) or {}
    return RunCaps(
        max_objects=int(classify_cfg.get("max_objects", DEFAULT_MAX_OBJECTS)),
        max_hours=float(classify_cfg.get("max_hours", DEFAULT_MAX_HOURS)),
        retry_overhead_factor=float(
            classify_cfg.get("retry_overhead_factor", DEFAULT_RETRY_OVERHEAD_FACTOR)
        ),
    )


def project_wall_clock_hours(
    est_tokens: int, tokens_per_sec: float | None, retry_overhead_factor: float
) -> float | None:
    """Project wall-clock hours from the token estimate + probed throughput.

    Returns ``None`` when ``tokens_per_sec`` is unknown/non-positive — an
    un-probed provider yields no projection (the caller treats this as "cannot
    validate NFR-7", never zero).
    """
    if not tokens_per_sec or tokens_per_sec <= 0:
        return None
    return (est_tokens * retry_overhead_factor) / tokens_per_sec / _SECONDS_PER_HOUR


def estimate_from_items(
    items: Sequence[dict], capabilities: Capabilities, caps: RunCaps
) -> dict:
    """Project cost for an explicit ``items`` set (the pure, testable core).

    ``est_tokens`` is the sum of the char-heuristic per-item token estimates
    (:func:`batch.estimate_item_tokens`) — exactly linear in the item count for
    uniform items — so the projection scales linearly with object count and
    inversely with ``tokens_per_sec``.
    """
    object_count = len(items)
    est_tokens = sum(batch.estimate_item_tokens(item) for item in items)
    tokens_per_sec = capabilities.tokens_per_sec
    hours = project_wall_clock_hours(
        est_tokens, tokens_per_sec, caps.retry_overhead_factor
    )
    within_nfr7 = hours is not None and hours <= NFR7_CEILING_HOURS

    refused_reasons: list[str] = []
    if hours is None:
        refused_reasons.append(
            "provider throughput unknown (probe returned tokens_per_sec=None) — "
            "cannot validate the NFR-7 ceiling; probe the provider first"
        )
    if object_count > caps.max_objects:
        refused_reasons.append(
            f"object_count {object_count} exceeds max_objects cap {caps.max_objects}"
        )
    if hours is not None and hours > caps.max_hours:
        refused_reasons.append(
            f"projected {hours:.2f} h exceeds max_hours cap {caps.max_hours:.2f} h"
        )

    return {
        "object_count": object_count,
        "est_tokens": est_tokens,
        "tokens_per_sec": tokens_per_sec,
        "retry_overhead_factor": caps.retry_overhead_factor,
        "projected_wall_clock_hours": hours,
        "nfr7_ceiling_hours": NFR7_CEILING_HOURS,
        "within_nfr7": within_nfr7,
        "max_objects": caps.max_objects,
        "max_hours": caps.max_hours,
        "refused": bool(refused_reasons),
        "refused_reasons": refused_reasons,
    }


def estimate_run(
    conn,
    capabilities: Capabilities,
    caps: RunCaps,
    *,
    classify_cfg: dict | None = None,
) -> dict:
    """Project cost for the catalog's Tier-2 remainder (FR-C8 estimator entry point).

    Reads the SAME two Tier-2 populations ``classify/tier2.py`` runs — the
    placement remainder (``batch.select_remainder``, D3-04-filtered) and the
    M1-deferred ambiguous trees (``batch.select_ambiguous_trees``) — so the
    estimate counts exactly what a run would classify. Each placement item is
    charged a synthetic excerpt of the configured ``placement_excerpt_kb`` so the
    projection reflects the FR-C3 CAS excerpt a real run would send. Read-only.
    """
    classify_cfg = classify_cfg or {}
    excerpt_kb = int(
        classify_cfg.get("placement_excerpt_kb", DEFAULT_PLACEMENT_EXCERPT_KB)
    )
    synthetic_excerpt = "x" * max(0, excerpt_kb) * 1024

    items: list[dict] = [
        {**item, "excerpt": synthetic_excerpt} for item in batch.select_remainder(conn)
    ]
    items.extend(batch.select_ambiguous_trees(conn))
    return estimate_from_items(items, capabilities, caps)


def enforce_caps(result: dict) -> None:
    """Raise :class:`CapExceeded` if ``result`` is a refused run (FR-C8).

    Idempotent guard the ``estimate`` command calls before it would ever hand a
    run to the provider — a refused run NEVER silently proceeds.
    """
    if result.get("refused"):
        raise CapExceeded("; ".join(result["refused_reasons"]) or "run refused")
