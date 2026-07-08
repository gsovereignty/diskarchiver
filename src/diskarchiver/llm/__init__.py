"""The Tier-2 local-LLM provider layer (Phase 3 / M2, NFR-11).

This package is the ONLY Tier-2 access path (NFR-11). A single :class:`Provider`
protocol (``probe`` / ``classify_batch`` / ``estimate_run``) fronts every
runtime; a concrete adapter is chosen by configuration alone through
:func:`get_provider` — never by an ``if model == ...`` branch. All adapters are
**local-only** (DD-12): the factory rejects any provider whose configured host
is not a loopback address.

The layer is pure and side-effect-free with respect to the archive: it NEVER
reads a source drive or the CAS. Placement excerpts are read UPSTREAM (03-05)
and passed in as item data, so this package stays deterministic and unit-testable
against the deterministic :class:`~diskarchiver.llm.adapters.mock.MockProvider`
before any real model exists.

Sub-modules:

  * :mod:`.protocol` — the ``Provider`` protocol + the frozen ``Capabilities``
    (fail-safe defaults: ``enforces_grammar=False``, ``tokens_per_sec=None``);
  * :mod:`.schema` — the single FR-C4 schema source → GBNF + JSON-schema;
  * :mod:`.validate` — a zero-dependency flat closed-enum validator;
  * :mod:`.prompt` — prompt rendering + content-hashed ``prompt_version``;
  * :mod:`.retry` — the parse→repair→single→review ladder (never drops/duplicates);
  * :mod:`.adapters` — concrete providers (``mock`` here; real adapters in 03-06).
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

__all__ = ["LLMConfigError", "get_provider"]

#: Loopback hostnames the local-only guard accepts (DD-12/V9). Any other host is
#: rejected — the abstraction admits no remote endpoints, ever (no cloud LLM).
#: This matches the two real adapters' stricter set exactly: ``0.0.0.0`` is the
#: unspecified/wildcard address, NOT loopback, so it is deliberately excluded
#: (WR-01 — the authoritative factory guard must not admit a non-loopback host).
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})

#: Config keys that may carry a provider endpoint (checked for locality).
_ENDPOINT_KEYS = ("base_url", "endpoint", "url")


class LLMConfigError(Exception):
    """The LLM provider could not be selected from configuration.

    Raised for an absent/unknown ``provider`` name and — critically — for any
    provider configured against a non-loopback host (DD-12/V9 local-only). This
    is a fail-closed guard: a misconfigured or remote endpoint never silently
    produces a working provider.
    """


def _extract_host(llm_cfg: dict[str, Any]) -> str | None:
    """Return the configured provider hostname, or ``None`` when none is given.

    Accepts either a full URL (``base_url``/``endpoint``/``url``) or a bare
    ``host`` (optionally ``host:port``). A provider with no host at all (the
    mock) returns ``None`` and is treated as local.
    """
    for key in _ENDPOINT_KEYS:
        value = llm_cfg.get(key)
        if isinstance(value, str) and value:
            parsed = urlsplit(value if "://" in value else "//" + value)
            if parsed.hostname:
                return parsed.hostname
    host = llm_cfg.get("host")
    if isinstance(host, str) and host:
        parsed = urlsplit("//" + host)
        return parsed.hostname or host
    return None


def _assert_local(llm_cfg: dict[str, Any]) -> None:
    """Reject a provider configured against a non-loopback host (DD-12/V9).

    The guard lives in the factory — before any adapter import — so it protects
    the real OpenAI-compatible / Ollama adapters (03-06) uniformly. The mock has
    no host and always passes.
    """
    host = _extract_host(llm_cfg)
    if host is None:
        return
    if host.lower() not in _LOCAL_HOSTS:
        raise LLMConfigError(
            f"non-local LLM provider host {host!r} rejected — Tier-2 is local-only "
            "(DD-12/V9); no cloud endpoint is permitted"
        )


def get_provider(config: Any):
    """Return the configured :class:`~diskarchiver.llm.protocol.Provider`.

    The concrete adapter is chosen ENTIRELY by ``config.llm['provider']`` (NFR-11
    — no ``if model == ...`` code path). Recognised names:
    ``mock`` (deterministic, this plan), ``openai_compat`` and ``ollama`` (real
    adapters landing in 03-06, lazily imported so this factory has no hard
    dependency on them). An unknown name — or a non-loopback host — raises
    :class:`LLMConfigError`.

    ``config`` is any object exposing an ``.llm`` mapping (the real
    :class:`~diskarchiver.config.Config` gains it in this plan's Task 4).
    """
    llm_cfg = getattr(config, "llm", None)
    if not isinstance(llm_cfg, dict):
        raise LLMConfigError("config.llm is not configured (expected a [llm] table)")

    name = llm_cfg.get("provider")
    if not name:
        raise LLMConfigError("no llm.provider configured")

    # Local-only guard BEFORE any adapter import (protects the 03-06 adapters too).
    _assert_local(llm_cfg)

    if name == "mock":
        from .adapters.mock import MockProvider

        return MockProvider()
    if name == "openai_compat":
        from .adapters.openai_compat import OpenAICompatProvider  # 03-06

        return OpenAICompatProvider(llm_cfg)
    if name == "ollama":
        from .adapters.ollama_native import OllamaProvider  # 03-06

        return OllamaProvider(llm_cfg)

    raise LLMConfigError(f"unknown llm.provider: {name!r}")
