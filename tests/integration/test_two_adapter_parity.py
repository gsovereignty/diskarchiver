"""NFR-11 two-adapter parity IT: MLX (OpenAI-compat) vs native Ollama (D3-02/D3-03).

The provider abstraction only earns its keep if runtime choice never changes the
*result*: the SAME batch of items, classified through the OpenAI-compatible
adapter and through the native Ollama adapter, must produce IDENTICAL catalog
effects — same disposition / category / skip_reason / needs_review routing — with
only the free-text ``rationale`` (and the free ``dest_path_suggestion``) allowed
to differ (Q-16). That is the concrete NFR-11 / NFR-12 portability guarantee.

This test needs two REAL local runtimes serving verified models — the Task 2
package-legitimacy checkpoint gates their install. It is therefore marked
``@pytest.mark.slow`` and SKIPS cleanly whenever either localhost endpoint is
unreachable (the default in CI and in any run before the manual install). It is
never a failure to skip; it is only meaningful once a human has installed and
verified both runtimes (end-of-phase human-check, alongside the pilot).
"""

from __future__ import annotations

import socket
from urllib.parse import urlsplit

import pytest

from diskarchiver.llm.adapters.ollama_native import _DEFAULT_BASE_URL as _OLLAMA_URL
from diskarchiver.llm.adapters.ollama_native import OllamaProvider
from diskarchiver.llm.adapters.openai_compat import (
    _DEFAULT_BASE_URL as _OPENAI_URL,
)
from diskarchiver.llm.adapters.openai_compat import (
    OpenAICompatProvider,
)
from diskarchiver.llm.retry import run_batch

pytestmark = pytest.mark.slow

#: The decision fields that MUST match across runtimes. Free-text fields
#: (``rationale``, ``dest_path_suggestion``) are deliberately excluded — only the
#: routing effect on the catalog has to agree.
_DECISION_FIELDS = ("disposition", "skip_reason", "category", "needs_review")


def _reachable(base_url: str) -> bool:
    """Return ``True`` iff a TCP connection to ``base_url``'s host:port succeeds."""
    parts = urlsplit(base_url)
    host = parts.hostname or "localhost"
    port = parts.port or (11434 if "11434" in base_url else 8080)
    try:
        with socket.create_connection((host, port), timeout=1.0):
            return True
    except OSError:
        return False


def _fixture_batch() -> list[dict]:
    """A tiny mixed disposition+placement batch with stable ids + input digests."""
    return [
        {
            "id": "obj-doc-1",
            "stage": "placement",
            "input_digest": "digest-doc-1",
            "directories": ["Documents/Taxes/2019"],
            "size": 20480,
            "mime": "application/pdf",
            "exif": None,
            "excerpt": "Invoice 2019 — annual tax summary and receipts.",
        },
        {
            "id": "tree-scaffold-1",
            "stage": "disposition",
            "input_digest": "digest-tree-1",
            "directories": ["AppData/Local/Temp"],
            "size": 5_000_000,
            "mime": "backup:app-scaffolding",
            "exif": {"member_count": 4200, "member_kinds": ["cache", "log"]},
        },
    ]


def _decision_view(result: dict) -> dict:
    """Project a run_batch result to its comparable catalog effect (no free text)."""
    verdict = result.get("verdict") or {}
    view = {"status": result.get("status"), "needs_review": result.get("needs_review")}
    for field in _DECISION_FIELDS:
        if field in verdict:
            view[field] = verdict[field]
    return view


def test_openai_compat_and_ollama_produce_identical_catalog_effects() -> None:
    """Same batch through both adapters ⇒ identical decision routing (NFR-11)."""
    if not _reachable(_OPENAI_URL):
        pytest.skip(
            f"OpenAI-compatible endpoint unreachable at {_OPENAI_URL} — install + "
            "verify the runtime (Task 2 checkpoint) before running this slow IT"
        )
    if not _reachable(_OLLAMA_URL):
        pytest.skip(
            f"Ollama endpoint unreachable at {_OLLAMA_URL} — install + verify the "
            "runtime (Task 2 checkpoint) before running this slow IT"
        )

    batch = _fixture_batch()
    openai_provider = OpenAICompatProvider({"base_url": _OPENAI_URL})
    ollama_provider = OllamaProvider({"base_url": _OLLAMA_URL})

    prompt_version = "parity-it-v1"
    openai_results = run_batch(batch, openai_provider, prompt_version)
    ollama_results = run_batch(batch, ollama_provider, prompt_version)

    # Never drop / never duplicate: one result per input item, aligned by order.
    assert len(openai_results) == len(batch)
    assert len(ollama_results) == len(batch)

    for item, oa, ol in zip(batch, openai_results, ollama_results, strict=True):
        assert oa["id"] == item["id"]
        assert ol["id"] == item["id"]
        # input_digest is echoed unchanged by both adapters (FR-C5 / Pitfall 6).
        assert oa["input_digest"] == item["input_digest"]
        assert ol["input_digest"] == item["input_digest"]
        # The decision routing must be identical; only free text may differ.
        assert _decision_view(oa) == _decision_view(ol), (
            f"runtime divergence for {item['id']}: "
            f"{_decision_view(oa)} != {_decision_view(ol)}"
        )
