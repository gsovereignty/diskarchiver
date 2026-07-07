"""The D3-03 native Ollama adapter (``/api/chat`` + ``format:``-schema).

The FALLBACK Tier-2 runtime (D3-03): a native Ollama server, reached over its
``/api/chat`` endpoint with the ``format:`` JSON-schema for first-class structured
output (``[CITED: docs.ollama.com/capabilities/structured-outputs]``). Uses only
stdlib :mod:`urllib.request` (zero new dependency, RESEARCH A2).

Local-only (DD-12 / V9 / threat T-3-02): the host is asserted loopback AT
CONSTRUCTION — a non-loopback endpoint is a spec violation and an exfiltration
risk for a sensitive corpus, and never yields a working provider.

Structured output (D3-05 / Pitfall 8): the ``format:`` schema is generated from
the single FR-C4 schema source and ``options.temperature`` is pinned to 0. Ollama
enforces the schema first-class, but it can still truncate mid-object, so
:meth:`probe` still reports ``enforces_grammar`` from a real round-trip check
(fail-safe ``False``) and every response is schema-validated + retry-laddered
upstream (T-3-06). Existence with the SAME output contract as the OpenAI-compatible
adapter is what the NFR-11 two-adapter parity IT proves.
"""

from __future__ import annotations

import json
import urllib.request
from collections.abc import Sequence
from typing import Any
from urllib.parse import urlsplit

from diskarchiver.llm.prompt import render_prompt
from diskarchiver.llm.protocol import Capabilities
from diskarchiver.llm.schema import schema_for, to_json_schema
from diskarchiver.llm.validate import SchemaError, validate

#: Loopback hosts accepted at construction (DD-12/V9). Anything else is rejected.
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})

#: Default localhost base URL for a native Ollama server (its default port).
_DEFAULT_BASE_URL = "http://localhost:11434"

#: Placeholder model tag — the real, human-verified tag is supplied via config
#: after the Task 2 package-legitimacy checkpoint (RESEARCH: Ollama tags [ASSUMED]).
_ASSUMED_MODEL = "[ASSUMED-ollama-model]"

#: Generous per-request timeout — local classification of one item can be slow.
_DEFAULT_TIMEOUT = 120.0
#: Short timeout for the capability probe's tiny request.
_PROBE_TIMEOUT = 30.0

#: Nanoseconds per second (Ollama reports ``eval_duration`` in ns).
_NS_PER_SEC = 1_000_000_000.0


class LocalHostError(ValueError):
    """The configured endpoint host is not loopback — rejected (DD-12/V9)."""


def _require_local(base_url: str) -> None:
    """Raise :class:`LocalHostError` unless ``base_url``'s host is loopback."""
    host = urlsplit(base_url).hostname
    if host is None or host.lower() not in _LOCAL_HOSTS:
        raise LocalHostError(
            f"non-local Ollama host {host!r} rejected — Tier-2 is local-only "
            "(DD-12/V9); no cloud endpoint is permitted"
        )


def _post_json(url: str, payload: dict, timeout: float) -> dict:
    """POST ``payload`` as JSON to ``url`` and return the decoded JSON response."""
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(  # noqa: S310 - localhost-only, guarded at construction
        url, data=data, headers={"Content-Type": "application/json"}, method="POST"
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
        return json.loads(resp.read().decode("utf-8"))


def _parse_verdict(content: object) -> object:
    """Parse the message content as JSON; return raw on failure (validator rejects)."""
    if not isinstance(content, str):
        return content
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        return content


class OllamaProvider:
    """D3-03 native Ollama :class:`~diskarchiver.llm.protocol.Provider`.

    Args:
        llm_cfg: the ``[llm]`` config table. Recognised keys: ``base_url``
            (localhost URL, default ``http://localhost:11434``), ``model`` (the
            human-verified tag; a placeholder until then), ``vision`` and
            ``max_context`` (probe hints), ``timeout``.
    """

    def __init__(self, llm_cfg: dict[str, Any] | None = None) -> None:
        cfg = llm_cfg or {}
        self._base_url = str(cfg.get("base_url") or _DEFAULT_BASE_URL).rstrip("/")
        _require_local(self._base_url)
        self._endpoint = self._base_url + "/api/chat"
        self._model = str(cfg.get("model") or _ASSUMED_MODEL)
        self._vision = bool(cfg.get("vision", False))
        self._max_context = int(cfg.get("max_context", 0) or 0)
        self._timeout = float(cfg.get("timeout", _DEFAULT_TIMEOUT))

    # ── request building ──────────────────────────────────────────────────────

    def _build_payload(self, item: dict) -> dict:
        """Build the ``/api/chat`` body for one item (``format:`` schema, temp 0)."""
        stage = item.get("stage", "disposition")
        rendered = render_prompt(stage, item, item.get("exemplars", []))
        schema = to_json_schema(schema_for(stage))
        return {
            "model": self._model,
            "stream": False,
            # D3-03: first-class structured output constrained by the FR-C4 schema.
            "format": schema,
            "options": {"temperature": 0},
            "messages": [
                {"role": "system", "content": rendered.system},
                {"role": "user", "content": rendered.data},
            ],
        }

    @staticmethod
    def _content(response: dict) -> object:
        """Extract the assistant message content from an Ollama ``/api/chat`` reply."""
        return (response.get("message") or {}).get("content")

    @staticmethod
    def _tokens_per_sec(response: dict) -> float | None:
        """Derive throughput from Ollama's ``eval_count`` / ``eval_duration`` (ns)."""
        count = response.get("eval_count")
        duration_ns = response.get("eval_duration")
        if (
            isinstance(count, (int, float))
            and isinstance(duration_ns, (int, float))
            and count > 0
            and duration_ns > 0
        ):
            return float(count) / (float(duration_ns) / _NS_PER_SEC)
        return None

    # ── Provider protocol ─────────────────────────────────────────────────────

    def probe(self) -> Capabilities:
        """Measure ``tokens_per_sec`` and detect grammar enforcement (NFR-11).

        Sends ONE tiny constrained request: ``tokens_per_sec`` comes from Ollama's
        reported ``eval_count`` / ``eval_duration``, and ``enforces_grammar`` is
        reported ``True`` only when the constrained output actually validates
        against the FR-C4 schema (Pitfall 8 — verify, don't assume; Ollama can
        still truncate). Any error leaves the fail-safe defaults intact.
        """
        probe_item = {"stage": "disposition", "directories": [], "size": 0}
        payload = self._build_payload(probe_item)
        response = _post_json(self._endpoint, payload, _PROBE_TIMEOUT)

        tokens_per_sec = self._tokens_per_sec(response)

        enforces = False
        try:
            validate(_parse_verdict(self._content(response)), schema_for("disposition"))
            enforces = True
        except SchemaError:
            enforces = False

        return Capabilities(
            vision=self._vision,
            max_context=self._max_context,
            tokens_per_sec=tokens_per_sec,
            enforces_grammar=enforces,
        )

    def classify_batch(
        self, items: Sequence[dict], prompt_version: str
    ) -> list[dict]:
        """Classify each item via a localhost ``/api/chat`` call; return FR-C5 envelopes.

        One request per item. Returns one ``{"id", "input_digest", "verdict"}``
        envelope per input item, in order; ``input_digest`` is echoed unchanged
        (Pitfall 6) and ``verdict`` is the parsed model output (possibly
        malformed — the caller validates + repairs).
        """
        results: list[dict] = []
        for item in items:
            payload = self._build_payload(item)
            response = _post_json(self._endpoint, payload, self._timeout)
            verdict = _parse_verdict(self._content(response))
            results.append(
                {
                    "id": item["id"],
                    "input_digest": item.get("input_digest"),
                    "verdict": verdict,
                }
            )
        return results

    def estimate_run(self, items: Sequence[dict]) -> dict:
        """Per-provider token/object shape for ``items`` (FR-C8 estimator input)."""
        from diskarchiver.llm import batch

        item_list = list(items)
        tokens = sum(batch.estimate_item_tokens(i) for i in item_list)
        return {"objects": len(item_list), "tokens": tokens}
