"""Tier-2 input selection + Q-18 token-budget batch packer (03-05 Task 1).

Three pure catalog reads feed the Tier-2 orchestrator (:mod:`diskarchiver.classify.tier2`):

  * :func:`select_remainder` — the PLACEMENT input set: unique keep objects that
    still lack a Tier-1 (``tier='rule'``) placement row AND are neither
    ``objects.sensitive=1`` (FR-S11) nor Time-Machine-only members (FR-C10). The
    two forced-override populations are filtered out UPSTREAM here so they can
    never enter the LLM's decision space (D3-04) — the exclusion mirrors the
    predicate ``rules.KEEP_DOMINANCE_SQL`` uses (defence-in-depth).
  * :func:`select_ambiguous_trees` — the M1-deferred DISPOSITION input set:
    ``tree_instances`` that are not a forced-keep class (``backup:time-machine``
    or all-sensitive members) and not already confidently Tier-1-skipped — the
    ambiguous OS/app-scaffolding-vs-user-data trees (G-11) M1 left at default-keep
    (D2-03) for the LLM to judge (FR-C9).
  * :func:`pack_batches` — groups items so ``fixed + Σinput + reserved ≤ ctx×0.8``
    with per-stage sizing (disposition metadata-only batches larger; placement
    excerpt-bearing batches smaller, Q-18). Each batch carries a stable resume
    key (the batch is the resume unit, NFR-2).

Everything here is catalog-only: SELECT-only reads, no provider call, no CAS read
(the placement excerpt is attached later, in ``classify/tier2.py``). The token
estimator is a deliberate char-heuristic, not a per-model tokenizer (RESEARCH
Don't-Hand-Roll: the packer only needs a bounded projection, not exactness).
"""

from __future__ import annotations

import json
import sqlite3

import blake3

from diskarchiver.classify import provenance
from diskarchiver.llm.protocol import Capabilities

#: Rough token cost of the stable instruction block (taxonomy + schema + exemplars),
#: charged once per batch. A deliberate over-estimate — the packer only needs a
#: safe bound (RESEARCH Q-18: bounded projection, not exactness).
FIXED_PROMPT_TOKENS = 512

#: Reserved output-token headroom charged per item (the model's JSON verdict).
RESERVED_OUTPUT_TOKENS = 128

#: Fraction of the context window the packer will fill (leaves generation headroom).
CTX_BUDGET_FRACTION = 0.8

#: Per-stage max items per batch (Q-18): disposition is metadata-only so batches
#: are larger; placement carries the Q-8 CAS excerpt so batches are smaller. The
#: token budget bounds it further whenever items are large.
DISPOSITION_MAX_BATCH = 10
PLACEMENT_MAX_BATCH = 4

#: ~4 chars/token char-heuristic (RESEARCH: not a per-model tokenizer).
_CHARS_PER_TOKEN = 4

_TM_KIND = "backup:time-machine"


def estimate_tokens(text: str) -> int:
    """Char-heuristic token estimate for ``text`` (>=1; never a per-model tokenizer)."""
    return max(1, (len(text) + _CHARS_PER_TOKEN - 1) // _CHARS_PER_TOKEN)


def _item_text(item: dict) -> str:
    """Serialize the model-visible fields of ``item`` for the token estimate."""
    return json.dumps(
        {
            "directories": item.get("directories") or [],
            "mime": item.get("mime"),
            "exif": item.get("exif"),
            "size": item.get("size"),
            "excerpt": item.get("excerpt"),
        },
        ensure_ascii=False,
        sort_keys=True,
    )


def estimate_item_tokens(item: dict) -> int:
    """Estimated input+output tokens one ``item`` contributes to a batch."""
    return estimate_tokens(_item_text(item)) + RESERVED_OUTPUT_TOKENS


def context_budget(capabilities: Capabilities) -> int:
    """Usable packing budget = ``max_context × 0.8``.

    Refuses to pack against an un-probed window (``max_context <= 0``): the
    estimator treats an unknown context as un-plannable rather than guessing
    (mirrors the fail-safe :class:`Capabilities` defaults).
    """
    ctx = getattr(capabilities, "max_context", 0) or 0
    if ctx <= 0:
        raise ValueError(
            "cannot pack Tier-2 batches against an un-probed context window "
            "(max_context <= 0); probe the provider first"
        )
    return int(ctx * CTX_BUDGET_FRACTION)


def _make_batch(items: list[dict], stage: str) -> dict:
    """Wrap ``items`` with a stable, content-derived resume key (NFR-2)."""
    ids = ",".join(str(i["id"]) for i in items)
    key = blake3.blake3(f"{stage}:{ids}".encode()).hexdigest()[:16]
    return {"items": items, "resume_key": key, "stage": stage}


def pack_batches(items: list[dict], capabilities: Capabilities, stage: str) -> list[dict]:
    """Group ``items`` into budget-bounded, resumable batches (Q-18).

    A new batch is opened when the current one would exceed either the per-stage
    item cap or the ``fixed + Σinput + reserved ≤ ctx×0.8`` token budget. Items
    are packed in the caller's (deterministic) order so batch composition — and
    thus the resume key — is reproducible across runs.
    """
    budget = context_budget(capabilities)
    max_batch = DISPOSITION_MAX_BATCH if stage == "disposition" else PLACEMENT_MAX_BATCH

    batches: list[dict] = []
    current: list[dict] = []
    current_tokens = FIXED_PROMPT_TOKENS
    for item in items:
        cost = estimate_item_tokens(item)
        if current and (len(current) >= max_batch or current_tokens + cost > budget):
            batches.append(_make_batch(current, stage))
            current = []
            current_tokens = FIXED_PROMPT_TOKENS
        current.append(item)
        current_tokens += cost
    if current:
        batches.append(_make_batch(current, stage))
    return batches


# ── placement remainder selection (D3-04 upstream filter) ─────────────────────

# Unique keep objects (disposition keep, no skip:*) lacking a Tier-1 placement row,
# excluding objects.sensitive=1 and objects all of whose live sightings are Time
# Machine members — the same predicate rules.KEEP_DOMINANCE_SQL uses (D3-04).
_REMAINDER_SQL = """
SELECT DISTINCT c.hash
FROM classifications c
WHERE c.stage='disposition' AND c.category='keep'
  AND NOT EXISTS (SELECT 1 FROM classifications s
                  WHERE s.hash=c.hash AND s.stage='disposition' AND s.category LIKE 'skip:%')
  AND NOT EXISTS (SELECT 1 FROM classifications p
                  WHERE p.hash=c.hash AND p.stage='placement' AND p.tier='rule')
  AND NOT EXISTS (SELECT 1 FROM objects o WHERE o.hash=c.hash AND o.sensitive=1)
  AND EXISTS (
        SELECT 1 FROM files f
        WHERE f.hash=c.hash AND f.missing_since_scan_id IS NULL
          AND (f.tree_instance_id IS NULL OR f.tree_instance_id NOT IN (
                 SELECT id FROM tree_instances WHERE kind='backup:time-machine'))
      )
ORDER BY c.hash
"""

_OBJECT_SIZE_SQL = "SELECT size FROM objects WHERE hash=?"

# Representative kind for a hash (prefer a non-null kind; deterministic tiebreak).
_KIND_FOR_HASH_SQL = (
    "SELECT kind FROM files "
    "WHERE hash=? AND missing_since_scan_id IS NULL "
    "ORDER BY (kind IS NULL), kind LIMIT 1"
)


def _stratified_sample(
    conn: sqlite3.Connection, hashes: list[bytes], limit: int
) -> list[bytes]:
    """Deterministic round-robin sample of ``hashes`` across ``files.kind``, ≤ ``limit``.

    Groups the (hash-ordered) remainder by representative kind and takes items
    round-robin across kinds, so every kind present (images, documents, audio,
    video, archives, …) is represented rather than the first-N — which, by hash
    order, would be dominated by one kind. Returns a HASH-ordered subset so batch
    composition and the NFR-2 resume keys stay reproducible across runs.
    """
    by_kind: dict[str, list[bytes]] = {}
    for h in hashes:
        row = conn.execute(_KIND_FOR_HASH_SQL, (h,)).fetchone()
        kind = row[0] if row and row[0] else "(none)"
        by_kind.setdefault(kind, []).append(h)
    ordered_kinds = sorted(by_kind)
    picked: list[bytes] = []
    depth = 0
    while len(picked) < limit and any(depth < len(by_kind[k]) for k in ordered_kinds):
        for k in ordered_kinds:
            if depth < len(by_kind[k]):
                picked.append(by_kind[k][depth])
                if len(picked) >= limit:
                    break
        depth += 1
    return sorted(picked)


def select_remainder(
    conn: sqlite3.Connection, limit: int | None = None
) -> list[dict]:
    """Yield the Tier-2 PLACEMENT input set (D3-04-filtered), ordered by hash.

    Each item is ``{id (hex hash), hash (bytes), stage='placement', directories
    (FR-Q4 ranked), size, mime, exif}`` — with NO excerpt (the CAS excerpt is
    attached upstream of the provider by ``classify/tier2.py``). Read-only.

    When ``limit`` is set and the remainder is larger, the set is reduced to a
    deterministic sample of ``limit`` objects stratified across kinds
    (:func:`_stratified_sample`) — for bounded dry-runs — otherwise the full
    remainder is returned unchanged.
    """
    hashes = [h for (h,) in conn.execute(_REMAINDER_SQL).fetchall()]
    if limit is not None and len(hashes) > limit:
        hashes = _stratified_sample(conn, hashes, limit)
    items: list[dict] = []
    for h in hashes:
        (size,) = conn.execute(_OBJECT_SIZE_SQL, (h,)).fetchone()
        directories = [d for d, _n in provenance.ranked_dirs(conn, h)]
        items.append(
            {
                "id": h.hex(),
                "hash": h,
                "stage": "placement",
                "directories": directories,
                "size": int(size or 0),
                "mime": None,
                "exif": None,
            }
        )
    return items


# ── ambiguous-tree selection (FR-C9 disposition input) ────────────────────────

# tree_instances in the M1-deferred default-keep set: NOT a forced-keep class
# (backup:time-machine, or all members sensitive → D3-04) and NOT already
# confidently Tier-1-skipped (some member lacks a disposition skip:* row).
_AMBIGUOUS_TREES_SQL = """
SELECT ti.id, ti.tree_hash, ti.root_path, ti.kind, ti.member_count, ti.total_bytes
FROM tree_instances ti
WHERE ti.kind <> 'backup:time-machine'
  AND EXISTS (
        SELECT 1 FROM files f JOIN objects o ON o.hash=f.hash
        WHERE f.tree_instance_id=ti.id AND f.missing_since_scan_id IS NULL AND o.sensitive=0)
  AND EXISTS (
        SELECT 1 FROM files f
        WHERE f.tree_instance_id=ti.id AND f.missing_since_scan_id IS NULL
          AND NOT EXISTS (SELECT 1 FROM classifications s
                          WHERE s.hash=f.hash AND s.stage='disposition'
                            AND s.category LIKE 'skip:%'))
ORDER BY ti.id
"""

_TREE_MEMBERS_SQL = (
    "SELECT path, kind FROM files "
    "WHERE tree_instance_id=? AND missing_since_scan_id IS NULL"
)


def _member_signal(conn: sqlite3.Connection, tree_id: int) -> tuple[list[str], list[str]]:
    """Return (ranked member parent-dirs, sorted distinct member kinds) for a tree."""
    dir_counts: dict[str, int] = {}
    kinds: set[str] = set()
    for path, kind in conn.execute(_TREE_MEMBERS_SQL, (tree_id,)):
        parent = path.replace("\\", "/").rpartition("/")[0]
        dir_counts[parent] = dir_counts.get(parent, 0) + 1
        if kind:
            kinds.add(kind)
    ranked = [d for d, _ in sorted(dir_counts.items(), key=lambda kv: (-kv[1], kv[0]))]
    return ranked, sorted(kinds)


def select_ambiguous_trees(conn: sqlite3.Connection) -> list[dict]:
    """Yield the M1-deferred default-keep ambiguous tree set (FR-C9), ordered by id.

    Each item is metadata-only (DD-2): ``{id, tree_id, tree_hash, stage=
    'disposition', root_path, kind, member_count, total_bytes, directories,
    size, mime (=kind), exif (member summary)}`` — NO excerpt. Read-only.
    """
    items: list[dict] = []
    for tid, tree_hash, root_path, kind, member_count, total_bytes in conn.execute(
        _AMBIGUOUS_TREES_SQL
    ).fetchall():
        ranked_dirs, member_kinds = _member_signal(conn, tid)
        items.append(
            {
                "id": f"tree:{tree_hash.hex()}",
                "tree_id": int(tid),
                "tree_hash": tree_hash,
                "stage": "disposition",
                "root_path": root_path,
                "kind": kind,
                "member_count": int(member_count),
                "total_bytes": int(total_bytes or 0),
                "directories": [root_path, *ranked_dirs],
                "size": int(total_bytes or 0),
                "mime": kind,
                "exif": {
                    "root_path": root_path,
                    "member_count": int(member_count),
                    "member_kinds": member_kinds,
                },
            }
        )
    return items
