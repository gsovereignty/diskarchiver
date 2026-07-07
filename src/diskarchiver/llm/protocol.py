"""The NFR-11 Provider contract + frozen ``Capabilities`` (RESEARCH Pattern 1).

One internal interface fronts every Tier-2 runtime; providers are selected in
configuration, never in code paths. The abstraction admits only local-only
adapters (DD-12) — the local-host guard lives in
:func:`diskarchiver.llm.get_provider`.

``Capabilities`` carries the per-runtime facts the retry ladder and the FR-C8
estimator depend on. Its defaults are deliberately FAIL-SAFE: an un-probed
endpoint is never assumed to enforce a grammar (``enforces_grammar=False`` ⇒
parse-repair downgrade, Pitfall 8) and never assumed to have a known throughput
(``tokens_per_sec=None``). This mirrors the platform layer's graceful-degrade
defaults (``probe_birthtime_settable`` → ``False``).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol, runtime_checkable


@dataclass(frozen=True)
class Capabilities:
    """Per-runtime facts, discovered by :meth:`Provider.probe` (NFR-11).

    * ``vision`` — the runtime can accept image input (FR-C6). Fail-safe default
      ``False`` (a text-only endpoint is never assumed vision-capable).
    * ``max_context`` — usable context window in tokens; ``0`` means "unknown /
      un-probed" (the estimator treats 0 as unbounded-unknown and refuses to pack).
    * ``tokens_per_sec`` — measured generation throughput; ``None`` until probed
      on real hardware (the NFR-7 projection is impossible without it).
    * ``enforces_grammar`` — the endpoint *enforces* constrained decoding (GBNF /
      JSON-schema), not merely *biases* toward it (D3-05/Pitfall 8). Fail-safe
      default ``False`` ⇒ the ladder assumes parse-repair is required.
    """

    vision: bool = False
    max_context: int = 0
    tokens_per_sec: float | None = None
    enforces_grammar: bool = False


@runtime_checkable
class Provider(Protocol):
    """The ONLY Tier-2 access path (NFR-11).

    Every conforming provider guarantees, regardless of runtime: results keyed by
    the caller-supplied item id, capture of each item's ``input_digest`` (FR-C5),
    and output that the caller can validate against the single FR-C4 schema. The
    provider itself does NOT read the CAS or any source path — item data
    (metadata, provenance, placement excerpt) is assembled upstream (03-05).
    """

    def probe(self) -> Capabilities:
        """Return the runtime :class:`Capabilities` (NFR-11 capability probe)."""
        ...

    def classify_batch(
        self, items: Sequence[dict], prompt_version: str
    ) -> list[dict]:
        """Classify ``items`` under ``prompt_version``.

        Returns one result envelope per item, aligned to ``items`` and carrying
        ``{"id", "input_digest", "verdict"}`` where ``verdict`` is the raw model
        output (a schema object when well-behaved; possibly malformed — the
        caller validates + repairs via the retry ladder). ``input_digest`` is the
        exact value handed in, reused across retries (FR-C5/Pitfall 6).
        """
        ...

    def estimate_run(self, items: Sequence[dict]) -> dict:
        """Project token cost + wall-clock for ``items`` (FR-C8 estimator input)."""
        ...
