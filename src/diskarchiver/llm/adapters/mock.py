"""A deterministic, network-free :class:`Provider` for the NFR-11 unit tests.

The mock echoes a fixed, schema-valid verdict per stage, records each item's
``input_digest`` so a test can assert FR-C5 capture, and exposes a
``malformed_ids`` knob that forces a structurally-invalid verdict for chosen item
ids — the driver for the retry-ladder tests (03-04 Task 3). By default it reports
``enforces_grammar=True`` (a well-behaved local backend); the knob flips it to
exercise the parse-repair downgrade path (Pitfall 8). It performs NO I/O.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from diskarchiver.llm.protocol import Capabilities


class MockProvider:
    """Deterministic mock implementing the NFR-11 :class:`Provider` contract.

    Args:
        enforces_grammar: value reported by :meth:`probe` (default ``True`` —
            a grammar-enforcing backend). Set ``False`` to exercise parse-repair.
        vision: reported vision capability.
        max_context: reported context window.
        tokens_per_sec: reported throughput (drives :meth:`estimate_run`).
        malformed_ids: item ids whose verdict is forced structurally invalid
            (missing the decision field + an out-of-range confidence).
    """

    def __init__(
        self,
        *,
        enforces_grammar: bool = True,
        vision: bool = False,
        max_context: int = 8192,
        tokens_per_sec: float | None = 100.0,
        malformed_ids: Iterable[str] | None = None,
    ) -> None:
        self._caps = Capabilities(
            vision=vision,
            max_context=max_context,
            tokens_per_sec=tokens_per_sec,
            enforces_grammar=enforces_grammar,
        )
        #: Item ids to corrupt on the NEXT (and every) classify_batch call.
        self.malformed_ids: set[str] = set(malformed_ids or ())
        #: id → input_digest captured across all calls (FR-C5 audit assertion).
        self.seen_digests: dict[str, str | None] = {}

    def probe(self) -> Capabilities:
        return self._caps

    def classify_batch(
        self, items: Sequence[dict], prompt_version: str
    ) -> list[dict]:
        """Return one ``{"id","input_digest","verdict"}`` envelope per item.

        Deterministic: the verdict depends only on the item's ``stage``. The
        ``input_digest`` handed in is echoed back unchanged (retries reuse it,
        Pitfall 6) and recorded in :attr:`seen_digests`.
        """
        results: list[dict] = []
        for item in items:
            item_id = item["id"]
            digest = item.get("input_digest")
            self.seen_digests[item_id] = digest
            if item_id in self.malformed_ids:
                verdict = self._malformed_verdict()
            else:
                verdict = self._valid_verdict(item.get("stage", "disposition"))
            results.append(
                {"id": item_id, "input_digest": digest, "verdict": verdict}
            )
        return results

    def estimate_run(self, items: Sequence[dict]) -> dict:
        """Trivial deterministic projection over ``items`` (FR-C8 shape)."""
        n = len(list(items))
        tokens = n * 100
        tps = self._caps.tokens_per_sec
        projected_seconds = (tokens / tps) if tps else None
        return {
            "objects": n,
            "tokens": tokens,
            "tokens_per_sec": tps,
            "projected_seconds": projected_seconds,
        }

    # ── deterministic verdict factories ──────────────────────────────────────

    @staticmethod
    def _valid_verdict(stage: str) -> dict:
        """A schema-valid verdict for ``stage`` (``rationale`` first, decision last)."""
        if stage == "placement":
            return {
                "rationale": "mock placement verdict",
                "category": "documents",
                "dest_path_suggestion": "documents/misc",
                "confidence": 0.99,
                "needs_review": False,
            }
        return {
            "rationale": "mock disposition verdict",
            "disposition": "keep",
            "skip_reason": None,
            "confidence": 0.99,
            "needs_review": False,
        }

    @staticmethod
    def _malformed_verdict() -> dict:
        """A structurally-invalid verdict: no decision field, confidence out of range."""
        return {"rationale": "malformed injection", "confidence": 2.0}
