"""Unit tests for the NFR-11 Provider contract + deterministic mock adapter (03-04 Task 1).

Covers the four behaviors the plan pins down:

  * ``Capabilities()`` defaults are fail-safe — ``enforces_grammar`` is ``False``
    and ``tokens_per_sec`` is ``None`` (an un-probed endpoint is never assumed to
    enforce a grammar or to have a known throughput);
  * :func:`get_provider` selects the concrete adapter by a config key ALONE
    (no ``if model ==`` branch) and rejects a non-localhost provider host
    (DD-12/V9 local-only posture);
  * the mock provider returns one result envelope per item, keyed by the item
    id, preserving the exact ``input_digest`` it was handed (FR-C5);
  * the mock can be told to inject malformed output for a given item id (the
    retry-ladder driver for Task 3).
"""

from __future__ import annotations

from dataclasses import FrozenInstanceError
from types import SimpleNamespace

import pytest

from diskarchiver.llm import LLMConfigError, get_provider
from diskarchiver.llm.adapters.mock import MockProvider
from diskarchiver.llm.protocol import Capabilities


def _config(**llm):
    """A minimal config-shaped object exposing only the ``.llm`` table."""
    return SimpleNamespace(llm=dict(llm))


def test_capabilities_defaults_are_fail_safe():
    caps = Capabilities()
    assert caps.enforces_grammar is False
    assert caps.tokens_per_sec is None
    assert caps.vision is False
    # frozen — an accidental mutation must raise, never silently change a probe.
    with pytest.raises(FrozenInstanceError):
        caps.enforces_grammar = True  # type: ignore[misc]


def test_get_provider_selects_mock_by_config_alone():
    provider = get_provider(_config(provider="mock"))
    assert isinstance(provider, MockProvider)
    # config-selected: no host needed for the mock.
    assert isinstance(provider.probe(), Capabilities)


def test_get_provider_rejects_non_localhost_host():
    for cfg in (
        _config(provider="openai_compat", base_url="http://example.com:11434/v1"),
        _config(provider="ollama", host="192.168.1.5:11434"),
        _config(provider="openai_compat", host="10.0.0.2"),
    ):
        with pytest.raises(LLMConfigError):
            get_provider(cfg)


def test_get_provider_rejects_wildcard_0_0_0_0():
    # WR-01: 0.0.0.0 is the unspecified/wildcard address, NOT loopback. The
    # authoritative factory guard must reject it just as the two real adapters do
    # (DD-12/T-3-02 local-only invariant — "admits no remote endpoints, ever").
    from diskarchiver import llm

    assert "0.0.0.0" not in llm._LOCAL_HOSTS
    for cfg in (
        _config(provider="openai_compat", base_url="http://0.0.0.0:8080/v1"),
        _config(provider="ollama", host="0.0.0.0:11434"),
        _config(provider="openai_compat", host="0.0.0.0"),
    ):
        with pytest.raises(LLMConfigError):
            get_provider(cfg)


def test_get_provider_allows_localhost_forms():
    # A localhost endpoint is permitted (the guard rejects only remote hosts).
    # The 03-06 openai_compat/ollama adapters now exist and construct against a
    # loopback host, so the guard passes and a real Provider is returned (no raise).
    from diskarchiver.llm.protocol import Provider

    for host in ("localhost:11434", "127.0.0.1", "http://localhost:1234/v1"):
        key = "base_url" if host.startswith("http") else "host"
        provider = get_provider(_config(provider="openai_compat", **{key: host}))
        assert isinstance(provider, Provider)


def test_get_provider_rejects_unknown_provider():
    with pytest.raises(LLMConfigError):
        get_provider(_config(provider="gpt5-cloud"))
    with pytest.raises(LLMConfigError):
        get_provider(_config())  # no provider key at all


def test_mock_classify_batch_keyed_by_id_preserves_input_digest():
    items = [
        {"id": "a", "input_digest": "digest-a", "stage": "disposition"},
        {"id": "b", "input_digest": "digest-b", "stage": "placement"},
    ]
    provider = MockProvider()
    results = provider.classify_batch(items, prompt_version="disp-v1+abc123")

    assert [r["id"] for r in results] == ["a", "b"]
    assert results[0]["input_digest"] == "digest-a"
    assert results[1]["input_digest"] == "digest-b"
    # captured what it was handed (FR-C5 audit).
    assert provider.seen_digests == {"a": "digest-a", "b": "digest-b"}
    # deterministic, schema-shaped verdicts per stage.
    assert results[0]["verdict"]["disposition"] == "keep"
    assert results[1]["verdict"]["category"] == "documents"


def test_mock_default_probe_enforces_grammar_with_knob():
    assert MockProvider().probe().enforces_grammar is True
    assert MockProvider(enforces_grammar=False).probe().enforces_grammar is False


def test_mock_malformed_injection_marks_only_targeted_ids():
    items = [
        {"id": "good", "input_digest": "d1", "stage": "disposition"},
        {"id": "bad", "input_digest": "d2", "stage": "disposition"},
    ]
    provider = MockProvider(malformed_ids={"bad"})
    results = {r["id"]: r for r in provider.classify_batch(items, "disp-v1+x")}

    assert results["good"]["verdict"]["disposition"] == "keep"
    # the malformed verdict is NOT a valid disposition object (missing decision).
    assert "disposition" not in results["bad"]["verdict"]
    # even a malformed result preserves the input_digest (retry reuses it).
    assert results["bad"]["input_digest"] == "d2"
