"""FR-C7 correction miner — exemplars + candidate Tier-1 rules (03-07 Task 2).

:func:`mine_corrections` is a READ-ONLY query over ``classifications WHERE
tier='manual'`` (the human corrections recorded by Gate approval) joined to the
object's catalog signals (``files.kind`` + parent directories). No new table is
required (RESEARCH A6). It returns two outputs:

  * a capped (≤ :data:`MAX_EXEMPLARS`), coverage-balanced, DETERMINISTIC exemplar
    block suitable for the ``llm/prompt`` exemplar slot. Because the exemplars are
    a pure, sorted function of the correction set, injecting them into the prompt
    changes ``prompt_version`` reproducibly (Pitfall 5) — provenance stays
    auditable, and no bucket crowds the others out (round-robin balancing);
  * CANDIDATE Tier-1 rules mined from recurring corrections — a repeated
    ``kind→bucket`` or ``path-token→bucket`` correction — returned as PROPOSALS
    for the user to approve into ``categories.toml``. They are NEVER auto-applied
    (§8.6.1, T-3-SC): a candidate is proposed only when a signal maps to ONE bucket
    consistently with at least :data:`MIN_RULE_SUPPORT` distinct backing objects.

The miner mutates NOTHING — not the catalog, not any config file. Corrections are
drawn from human-approved rows only and injected through the same fenced prompt
slot, so the feedback loop cannot smuggle unreviewed content into the model input
(T-3-01).
"""

from __future__ import annotations

import sqlite3
from collections import defaultdict
from dataclasses import dataclass

#: Exemplar-block bounds (Q-19 / prompt template reserves 3–8 slots).
MAX_EXEMPLARS = 8
MIN_EXEMPLARS = 3

#: A signal must back at least this many DISTINCT corrected objects — all agreeing
#: on one bucket — before it is proposed as a candidate Tier-1 rule.
MIN_RULE_SUPPORT = 2


@dataclass(frozen=True)
class Correction:
    """One human placement correction + its object signals (deterministic)."""

    hash_hex: str
    category: str
    kind: str | None
    dir_tokens: tuple[str, ...]


@dataclass(frozen=True)
class CandidateRule:
    """A PROPOSED Tier-1 rule mined from recurring corrections (never auto-applied).

    ``signal`` is ``kind:<kind>`` or ``path:<token>``; ``category`` the target
    top-level bucket; ``support`` the number of distinct corrected objects backing
    it. The user approves it into ``categories.toml`` — the miner writes nothing.
    """

    signal: str
    category: str
    support: int
    stage: str = "placement"


@dataclass(frozen=True)
class MinedFeedback:
    """The miner's read-only output: an exemplar block + candidate rule proposals."""

    exemplars: tuple[dict, ...]
    candidate_rules: tuple[CandidateRule, ...]


_MANUAL_CORRECTIONS_SQL = (
    "SELECT hash, category FROM classifications "
    "WHERE stage='placement' AND tier='manual' AND status IN ('approved','modified') "
    "ORDER BY hash"
)

_OBJECT_SIGNALS_SQL = (
    "SELECT kind, path FROM files "
    "WHERE hash=? AND missing_since_scan_id IS NULL"
)


def _parent_dir_tokens(path: str) -> list[str]:
    """Lowercased parent-directory components of ``path`` (the basename dropped)."""
    parts = [p for p in path.replace("\\", "/").split("/") if p]
    return [p.lower() for p in parts[:-1]]  # drop the basename


def _load_corrections(conn: sqlite3.Connection) -> list[Correction]:
    """Read manual corrections + their object signals (read-only, deterministic)."""
    corrections: list[Correction] = []
    for h, category in conn.execute(_MANUAL_CORRECTIONS_SQL).fetchall():
        kinds: set[str] = set()
        tokens: set[str] = set()
        for kind, path in conn.execute(_OBJECT_SIGNALS_SQL, (h,)).fetchall():
            if kind:
                kinds.add(kind)
            tokens.update(_parent_dir_tokens(path))
        resolved_kind = sorted(kinds)[0] if kinds else None
        corrections.append(
            Correction(
                hash_hex=h.hex(),
                category=category,
                kind=resolved_kind,
                dir_tokens=tuple(sorted(tokens)),
            )
        )
    return corrections


def _build_exemplars(corrections: list[Correction]) -> tuple[dict, ...]:
    """Round-robin a capped, coverage-balanced, deterministic exemplar block.

    Corrections are grouped by corrected bucket (buckets sorted; within a bucket
    sorted by object hash), then drawn one-per-bucket in rounds until the cap is
    reached — so a dominant bucket never crowds the others out.
    """
    by_bucket: dict[str, list[Correction]] = defaultdict(list)
    for corr in sorted(corrections, key=lambda c: (c.category, c.hash_hex)):
        by_bucket[corr.category].append(corr)

    picked: list[Correction] = []
    buckets = sorted(by_bucket)
    index = 0
    while len(picked) < MAX_EXEMPLARS and any(by_bucket[b] for b in buckets):
        bucket = buckets[index % len(buckets)]
        if by_bucket[bucket]:
            picked.append(by_bucket[bucket].pop(0))
        index += 1

    return tuple(
        {
            "stage": "placement",
            "category": corr.category,
            "kind": corr.kind,
            "directories": list(corr.dir_tokens),
        }
        for corr in picked
    )


def _mine_candidate_rules(corrections: list[Correction]) -> tuple[CandidateRule, ...]:
    """Propose ``kind→bucket`` / ``path-token→bucket`` rules from recurring corrections.

    A signal is proposed only when it maps to a SINGLE bucket across at least
    :data:`MIN_RULE_SUPPORT` distinct corrected objects (an ambiguous signal that
    maps to >1 bucket is never proposed). Proposals only — never written.
    """
    # signal → bucket → set of backing object hashes (distinct-object support).
    support: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for corr in corrections:
        if corr.kind:
            support[f"kind:{corr.kind}"][corr.category].add(corr.hash_hex)
        for token in corr.dir_tokens:
            support[f"path:{token}"][corr.category].add(corr.hash_hex)

    proposals: list[CandidateRule] = []
    for signal, buckets in support.items():
        if len(buckets) != 1:
            continue  # ambiguous signal (maps to >1 bucket) — never proposed
        (category, hashes), = buckets.items()
        if len(hashes) >= MIN_RULE_SUPPORT:
            proposals.append(CandidateRule(signal=signal, category=category, support=len(hashes)))

    proposals.sort(key=lambda r: (r.signal, r.category))
    return tuple(proposals)


def mine_corrections(conn: sqlite3.Connection) -> MinedFeedback:
    """Mine manual corrections into exemplars + candidate Tier-1 rules (FR-C7).

    Read-only: issues only ``SELECT`` statements and writes nothing to the catalog
    or any config file. Deterministic for a fixed correction set.
    """
    corrections = _load_corrections(conn)
    return MinedFeedback(
        exemplars=_build_exemplars(corrections),
        candidate_rules=_mine_candidate_rules(corrections),
    )
