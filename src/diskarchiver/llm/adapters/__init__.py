"""Concrete :class:`~diskarchiver.llm.protocol.Provider` adapters.

  * :mod:`.mock` — a deterministic, network-free provider with a malformed-output
    injection knob; the substrate for the whole NFR-11 unit-test surface (03-04).
  * ``openai_compat`` / ``ollama_native`` — the two real local runtimes (D3-02 /
    D3-03), landing in 03-06. They are lazily imported by
    :func:`diskarchiver.llm.get_provider`, so this package has no hard dependency
    on them and the mock-driven tests run with zero external services.
"""

from __future__ import annotations
