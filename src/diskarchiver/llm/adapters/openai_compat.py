"""The D3-02 OpenAI-compatible adapter (MLX / LM Studio / llama.cpp / vLLM).

This is the PRIMARY Tier-2 runtime path (D3-02): MLX is served over its
OpenAI-compatible HTTP endpoint, so no bespoke code path is needed — MLX is a
config choice, not an ``if model == ...`` branch (NFR-11). The adapter POSTs to a
configured **localhost** ``/v1/chat/completions`` using only stdlib
:mod:`urllib.request` (zero new dependency, RESEARCH A2).

Local-only (DD-12 / V9 / threat T-3-02): the corpus contains sensitive material,
so a non-loopback endpoint is both a spec violation and an exfiltration risk. The
host is asserted loopback AT CONSTRUCTION (defence-in-depth alongside the
:func:`diskarchiver.llm.get_provider` factory guard) — a remote endpoint never
yields a working provider.

Structured output (D3-05): the request carries ``response_format`` derived from
the single FR-C4 schema *where the endpoint supports it*. Per Pitfall 8 an
OpenAI-compatible endpoint may only *bias* toward the schema rather than *enforce*
it, so :meth:`probe` reports ``enforces_grammar`` from a real round-trip check and
defaults to ``False`` — every response is still schema-validated + retry-laddered
upstream (T-3-06). Temperature is pinned to 0.
"""

from __future__ import annotations

import json
import time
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

#: Default localhost base URL for an OpenAI-compatible server (MLX default port).
_DEFAULT_BASE_URL = "http://localhost:8080/v1"

#: Placeholder model tag — the real, human-verified tag is supplied via config
#: after the Task 2 package-legitimacy checkpoint. Never a name presented as
#: verified (RESEARCH Package Legitimacy Audit: model tags are [ASSUMED]).
_ASSUMED_MODEL = "[ASSUMED-openai-compat-model]"

#: Generous per-request timeout — local classification of one item can be slow.
_DEFAULT_TIMEOUT = 120.0
#: Short timeout for the capability probe's tiny request.
_PROBE_TIMEOUT = 30.0


class LocalHostError(ValueError):
    """The configured endpoint host is not loopback — rejected (DD-12/V9)."""


def _require_local(base_url: str) -> None:
    """Raise :class:`LocalHostError` unless ``base_url``'s host is loopback."""
    host = urlsplit(base_url).hostname
    if host is None or host.lower() not in _LOCAL_HOSTS:
        raise LocalHostError(
            f"non-local OpenAI-compatible host {host!r} rejected — Tier-2 is "
            "local-only (DD-12/V9); no cloud endpoint is permitted"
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
    """Parse the model's message content as JSON; return raw on failure.

    A non-JSON / non-object result is returned unchanged so the upstream
    :func:`~diskarchiver.llm.validate.validate` rejects it and the retry ladder
    repairs or routes it to review (never a silent drop).
    """
    if not isinstance(content, str):
        return content
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        return content


class OpenAICompatProvider:
    """D3-02 OpenAI-compatible :class:`~diskarchiver.llm.protocol.Provider`.

    Args:
        llm_cfg: the ``[llm]`` config table. Recognised keys: ``base_url``
            (localhost URL, default ``http://localhost:8080/v1``), ``model``
            (the human-verified tag; a placeholder until then), ``vision`` and
            ``max_context`` (probe hints), ``timeout``.
    """

    def __init__(self, llm_cfg: dict[str, Any] | None = None) -> None:
        cfg = llm_cfg or {}
        self._base_url = str(cfg.get("base_url") or _DEFAULT_BASE_URL).rstrip("/")
        _require_local(self._base_url)
        self._endpoint = self._base_url + "/chat/completions"
        self._model = str(cfg.get("model") or _ASSUMED_MODEL)
        self._vision = bool(cfg.get("vision", False))
        self._max_context = int(cfg.get("max_context", 0) or 0)
        self._timeout = float(cfg.get("timeout", _DEFAULT_TIMEOUT))

    # ── request building ──────────────────────────────────────────────────────

    def _build_payload(self, item: dict, *, max_tokens: int | None = None) -> dict:
        """Build the ``/v1/chat/completions`` body for one item (temperature 0)."""
        stage = item.get("stage", "disposition")
        rendered = render_prompt(stage, item, item.get("exemplars", []))
        schema = to_json_schema(schema_for(stage))
        payload: dict[str, Any] = {
            "model": self._model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": rendered.system},
                {"role": "user", "content": rendered.data},
            ],
            # D3-05: constrain where supported; probe determines real enforcement.
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "verdict", "schema": schema, "strict": True},
            },
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        return payload

    @staticmethod
    def _content(response: dict) -> object:
        """Extract the assistant message content from an OpenAI-shaped response."""
        choices = response.get("choices") or []
        if not choices:
            return None
        return (choices[0].get("message") or {}).get("content")

    # ── Provider protocol ─────────────────────────────────────────────────────

    def probe(self) -> Capabilities:
        """Measure ``tokens_per_sec`` and detect grammar enforcement (NFR-11).

        Sends ONE tiny constrained request: it times generation for a throughput
        estimate and checks whether the constrained output actually validates
        against the FR-C4 schema. ``enforces_grammar`` is only reported ``True``
        when that round-trip conforms — otherwise it stays ``False`` (Pitfall 8:
        "verify, don't assume"; a merely-biasing endpoint must downgrade to
        parse-repair). Any error leaves the fail-safe defaults intact.
        """
        probe_item = {"stage": "disposition", "directories": [], "size": 0}
        payload = self._build_payload(probe_item, max_tokens=128)
        start = time.monotonic()
        response = _post_json(self._endpoint, payload, _PROBE_TIMEOUT)
        elapsed = max(time.monotonic() - start, 1e-6)

        usage = response.get("usage") or {}
        completion_tokens = usage.get("completion_tokens")
        tokens_per_sec = (
            float(completion_tokens) / elapsed
            if isinstance(completion_tokens, (int, float)) and completion_tokens > 0
            else None
        )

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
        """Classify each item via a localhost request; return FR-C5 envelopes.

        One request per item (the prompt is single-item). Returns one
        ``{"id", "input_digest", "verdict"}`` envelope per input item, in order;
        ``input_digest`` is echoed unchanged (reused across retries, Pitfall 6)
        and ``verdict`` is the parsed model output (possibly malformed — the
        caller validates + repairs).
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
        """Per-provider token/object shape for ``items`` (FR-C8 estimator input).

        A lightweight char-heuristic projection; the authoritative FR-C8 run
        estimator (:mod:`diskarchiver.llm.estimate`) combines this with a probed
        ``tokens_per_sec`` and the hard caps.
        """
        from diskarchiver.llm import batch

        item_list = list(items)
        tokens = sum(batch.estimate_item_tokens(i) for i in item_list)
        return {"objects": len(item_list), "tokens": tokens}
