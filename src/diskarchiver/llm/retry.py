"""The provider-agnostic parse→repair→single→review retry ladder (Q-17).

Every Tier-2 result is untrusted until it passes the FR-C4 validator. This ladder
is the shared contract that turns a probabilistic provider into a never-drop /
never-duplicate pipeline:

  1. **parse + validate** the provider's verdict against the single schema;
  2. on failure, **repair** — re-prompt up to :data:`MAX_REPAIR_ATTEMPTS` times
     (constrained decoding usually fixes structure; repair is the downgrade path);
  3. a batch item that still fails falls back to a **single-object** call
     (:func:`run_batch` → :func:`run_ladder`);
  4. a persistently-malformed item is routed to review as ``needs_review`` —
     never dropped, never duplicated.

Across every attempt the item's ``input_digest`` is REUSED unchanged (Pitfall 6)
so the downstream ``ON CONFLICT(hash, stage, tier, source)`` upsert stays
idempotent (FR-C5). The ladder itself performs no I/O and never touches the CAS.

A new ``prompt_version`` supersedes prior Tier-2 rows on re-run — the writer in
03-05 applies :data:`SUPERSEDE_ON_PROMPT_CHANGE_SQL`, mirroring the
``disposition.decisions`` supersede idiom (§8.6.1).
"""

from __future__ import annotations

from collections.abc import Sequence

from diskarchiver.llm.protocol import Provider
from diskarchiver.llm.schema import schema_for
from diskarchiver.llm.validate import SchemaError, validate

#: Max repair re-prompts after the initial attempt (Q-17: "max ~2 repair attempts").
MAX_REPAIR_ATTEMPTS = 2


def tier2_source(model: str, prompt_version: str) -> str:
    """The ``classifications.source`` value for a Tier-2 row: ``<model>+<prompt_version>``.

    §8.6.1 cross-tier resolution keys on this: a NEW prompt_version yields a NEW
    source, so prior rows are superseded rather than overwritten.
    """
    return f"{model}+{prompt_version}"


#: Supersede prior active Tier-2 rows whose source differs from the current run's
#: (i.e. a changed prompt_version), mirroring decisions._MANUAL_SUPERSEDE_SQL.
#: Applied by the Tier-2 writer (03-05) BEFORE the current-run upsert; parameters
#: are (hash, stage, current_source).
SUPERSEDE_ON_PROMPT_CHANGE_SQL = (
    "UPDATE classifications SET status='superseded' "
    "WHERE hash=? AND stage=? AND tier='llm' AND status='proposed' AND source<>?"
)


def _ok_result(item: dict, input_digest, prompt_version: str, verdict: dict, attempts: int) -> dict:
    return {
        "id": item["id"],
        "stage": item.get("stage", "disposition"),
        "input_digest": input_digest,
        "prompt_version": prompt_version,
        "verdict": verdict,
        "needs_review": bool(verdict.get("needs_review", False)),
        "status": "ok",
        "attempts": attempts,
    }


def _review_result(item: dict, input_digest, prompt_version: str, attempts: int) -> dict:
    """A never-dropped placeholder: valid-verdict-absent, routed to review."""
    return {
        "id": item["id"],
        "stage": item.get("stage", "disposition"),
        "input_digest": input_digest,
        "prompt_version": prompt_version,
        "verdict": None,
        "needs_review": True,
        "status": "needs_review",
        "attempts": attempts,
    }


def run_ladder(
    item: dict,
    provider: Provider,
    prompt_version: str,
    input_digest,
    *,
    max_repairs: int = MAX_REPAIR_ATTEMPTS,
) -> dict:
    """Run the full retry ladder for ONE item; return exactly one result dict.

    The same ``input_digest`` is stamped onto every attempt's item (reused across
    retries, Pitfall 6). Returns an ``ok`` result on the first schema-valid
    verdict, else a ``needs_review`` result after ``1 + max_repairs`` attempts —
    never raising, never dropping, never duplicating.
    """
    stage = item.get("stage", "disposition")
    schema = schema_for(stage)
    attempt_item = {**item, "input_digest": input_digest}

    attempts = 0
    for _ in range(max_repairs + 1):  # initial attempt + repair attempts
        attempts += 1
        envelopes = provider.classify_batch([attempt_item], prompt_version)
        candidate = envelopes[0].get("verdict")
        try:
            verdict = validate(candidate, schema)
        except SchemaError:
            continue
        return _ok_result(item, input_digest, prompt_version, verdict, attempts)

    return _review_result(item, input_digest, prompt_version, attempts)


def run_batch(
    items: Sequence[dict],
    provider: Provider,
    prompt_version: str,
) -> list[dict]:
    """Classify ``items`` as a batch, falling back to single-object for failures.

    Returns exactly one result per input item, in input order (no drop, no
    duplicate). A batch item whose verdict validates is accepted directly; one
    that fails is retried via :func:`run_ladder` (the single-object + repair
    fallback), reusing the ``input_digest`` the provider captured.
    """
    envelopes = provider.classify_batch(items, prompt_version)
    results: list[dict] = []
    for item, env in zip(items, envelopes, strict=True):
        stage = item.get("stage", "disposition")
        input_digest = env.get("input_digest", item.get("input_digest"))
        try:
            verdict = validate(env.get("verdict"), schema_for(stage))
        except SchemaError:
            results.append(run_ladder(item, provider, prompt_version, input_digest))
            continue
        results.append(_ok_result(item, input_digest, prompt_version, verdict, 1))
    return results
