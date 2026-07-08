"""FR-C9 Tier-2 disposition of ambiguous trees + Q-20 keep-dominance propagation.

Two responsibilities, both G1-critical (a false disposition-skip is permanent
data loss at retirement, Pitfall 4):

  * :func:`classify_ambiguous_trees` obtains the INITIAL Tier-2 disposition
    verdict for the M1-deferred ambiguous trees. It builds a METADATA-ONLY tree
    item (root + ranked member dirs + member-kind summary + size + member_count;
    NO content excerpt — disposition is metadata-only, DD-2), runs it through the
    provider + retry ladder, validates against ``DISPOSITION_SCHEMA``, and records
    ONE ``stage='disposition' tier='llm'`` row per tree (``source=model+prompt_version``,
    ``input_digest`` captured). The FR-C4 keep-default is hard-coded: a skip below
    the strict disposition-skip threshold — or any malformed / low-confidence /
    model-``needs_review`` verdict — is recorded as ``keep`` + needs_review, NEVER
    a silent tree-skip (D3-10). Sensitive / Time Machine trees never reach the
    model (filtered upstream in :func:`batch.select_ambiguous_trees`, D3-04).

  * :func:`propagate` DERIVES per-object dispositions from the recorded tree
    verdicts by REUSING ``rules.KEEP_DOMINANCE_SQL`` (Pattern 5 / Q-20), not a new
    algorithm: every live sighting of a member object is staged with the tree's
    verdict inside the tree and ``keep`` everywhere else, then keep-dominance
    composes — ``skip`` only if EVERY sighting is under a skip, else ``keep`` —
    with the two absolute overrides (``objects.sensitive=1``, Time Machine member)
    applied inside that same SQL. It never mutates the recorded tree verdict.

Because a tree is not a content object, its verdict row is keyed by the tree's
``tree_hash``; an ``objects`` row for that hash is backfilled first so the
``classifications.hash → objects(hash)`` FK holds (mirroring the objects backfill
in :func:`rules.compose_object_dispositions`). Such a row is inert: no ``files``
sighting references a tree_hash, so it never appears in ``v_unaccounted`` / dedup.

Writes go directly through the single catalog connection with parameterized
module-constant upserts and a per-batch ``events.emit`` + ``commit`` (the
``approve.py`` atomic-per-unit pattern) so the pass is resumable from the last
committed batch (NFR-2). The orchestrator (:mod:`diskarchiver.classify.tier2`)
runs this single-threaded, so there is exactly one writer on the one connection.
"""

from __future__ import annotations

import sqlite3

import blake3

from diskarchiver import events
from diskarchiver.disposition import rules
from diskarchiver.llm import batch
from diskarchiver.llm import prompt as prompt_mod
from diskarchiver.llm.retry import SUPERSEDE_ON_PROMPT_CHANGE_SQL, run_batch, tier2_source

#: Strict default disposition-skip confidence floor (pilot-tunable, D3-11): below
#: this a model skip falls back to keep + needs_review. Conservative placeholder.
DEFAULT_DISPOSITION_SKIP_MIN_CONFIDENCE = 0.90

#: The tree/object disposition upsert (tier='llm'), modelled on
#: rules._CLASSIFICATION_UPSERT_SQL. ON CONFLICT keeps re-runs idempotent (FR-C5).
_DISPOSITION_LLM_UPSERT_SQL = (
    "INSERT INTO classifications "
    "(hash, stage, tier, source, category, confidence, rationale, input_digest, "
    "status, created_at) "
    "VALUES (?, 'disposition', 'llm', ?, ?, ?, ?, ?, 'proposed', ?) "
    "ON CONFLICT(hash, stage, tier, source) DO UPDATE SET "
    "category=excluded.category, confidence=excluded.confidence, "
    "rationale=excluded.rationale, input_digest=excluded.input_digest, "
    "status='proposed', created_at=excluded.created_at"
)


def _input_digest(stage: str, item: dict, exemplars) -> str:
    """BLAKE3 of exactly the rendered model input (FR-C5); reused across retries."""
    rendered = prompt_mod.render_prompt(stage, item, list(exemplars))
    return blake3.blake3(rendered.full.encode("utf-8")).hexdigest()


def _tree_verdict_row(
    result: dict, skip_threshold: float
) -> tuple[str, bool, float | None, str | None]:
    """Map one retry-ladder result to ``(category, needs_review, confidence, rationale)``.

    Keep-default (FR-C4/D3-10): a skip is recorded ONLY when the model returned a
    ``skip`` with a concrete reason, was not itself ``needs_review``, and cleared
    the strict threshold. Everything else — a keep, a below-threshold skip, a
    reason-less skip, or a malformed (needs_review) result — records ``keep``.
    """
    if result.get("status") == "needs_review" or result.get("verdict") is None:
        return rules.KEEP, True, None, None

    verdict = result["verdict"]
    disposition = verdict["disposition"]
    confidence = verdict["confidence"]
    reason = verdict["skip_reason"]
    model_review = bool(verdict["needs_review"])
    rationale = verdict.get("rationale")

    confident_skip = (
        disposition == "skip"
        and reason is not None
        and not model_review
        and confidence >= skip_threshold
    )
    if confident_skip:
        return rules.skip(reason), False, confidence, rationale

    # keep-default; flag needs_review whenever the model hedged toward skip/review.
    needs_review = disposition == "skip" or model_review or confidence < skip_threshold
    return rules.KEEP, needs_review, confidence, rationale


def classify_ambiguous_trees(
    conn: sqlite3.Connection,
    provider,
    model: str,
    prompt_version: str,
    *,
    exemplars=(),
    skip_threshold: float = DEFAULT_DISPOSITION_SKIP_MIN_CONFIDENCE,
    capabilities=None,
) -> list[dict]:
    """Classify the M1-deferred ambiguous trees metadata-only (FR-C9); one row per tree.

    Returns a list of per-tree result dicts (``tree_id``, ``tree_hash``, ``id``,
    ``source``, ``category``, ``needs_review``, ``confidence``, ``input_digest``).
    Writes are committed per batch (the resume unit).
    """
    trees = batch.select_ambiguous_trees(conn)
    if not trees:
        return []

    source = tier2_source(model, prompt_version)
    caps = capabilities if capabilities is not None else provider.probe()

    # Backfill an objects row per tree_hash so the classifications FK holds
    # (mirrors rules.compose_object_dispositions). Inert: no files sight a tree.
    conn.executemany(
        "INSERT OR IGNORE INTO objects(hash, size, state) VALUES(?,?, 'pending')",
        [(t["tree_hash"], t["total_bytes"]) for t in trees],
    )
    for tree in trees:
        # Thread the mined FR-C7 exemplars onto the item the adapter reads (WR-03):
        # the adapters render from ``item.get("exemplars", [])``, so the rendered
        # prompt matches EXACTLY the exemplar list folded into ``input_digest`` —
        # no digest/render divergence when exemplars are non-empty (FR-C5).
        tree["exemplars"] = list(exemplars)
        tree["input_digest"] = _input_digest("disposition", tree, exemplars)

    results: list[dict] = []
    for group in batch.pack_batches(trees, caps, "disposition"):
        items = group["items"]
        ladder = run_batch(items, provider, prompt_version)
        created_at = events.utc_now()
        rows: list[tuple] = []
        for item, result in zip(items, ladder, strict=True):
            category, needs_review, confidence, rationale = _tree_verdict_row(
                result, skip_threshold
            )
            rows.append(
                (item["tree_hash"], source, category, confidence, rationale,
                 item["input_digest"], created_at)
            )
            results.append(
                {
                    "tree_id": item["tree_id"],
                    "tree_hash": item["tree_hash"],
                    "id": item["id"],
                    "source": source,
                    "category": category,
                    "needs_review": needs_review,
                    "confidence": confidence,
                    "input_digest": item["input_digest"],
                }
            )
        for row in rows:
            conn.execute(SUPERSEDE_ON_PROMPT_CHANGE_SQL, (row[0], "disposition", source))
        conn.executemany(_DISPOSITION_LLM_UPSERT_SQL, rows)
        events.emit(
            conn,
            "classify-tier2-batch",
            "disposition",
            {"batch": group["resume_key"], "trees": len(rows)},
        )
        conn.commit()
    return results


_SKIP_TREE_VERDICTS_SQL = (
    "SELECT ti.id, c.category, c.confidence, c.input_digest "
    "FROM classifications c JOIN tree_instances ti ON ti.tree_hash = c.hash "
    "WHERE c.stage='disposition' AND c.tier='llm' AND c.source=? "
    "  AND c.status='proposed' AND c.category LIKE 'skip:%'"
)


def propagate(conn: sqlite3.Connection, source: str) -> int:
    """Derive per-object dispositions from the tree verdicts by keep-dominance (Q-20).

    Reuses ``rules.KEEP_DOMINANCE_SQL`` — every live sighting of a member object
    is staged with the tree's skip verdict inside the tree and ``keep`` elsewhere,
    then that SQL composes to one verdict per object with the sensitive / Time
    Machine absolute overrides. Writes one ``stage='disposition' tier='llm'`` row
    per member object; commits once. Returns the number of objects written.
    """
    skip_trees = {
        int(tid): (category, confidence, input_digest)
        for tid, category, confidence, input_digest in conn.execute(
            _SKIP_TREE_VERDICTS_SQL, (source,)
        ).fetchall()
    }
    if not skip_trees:
        return 0

    tids = tuple(skip_trees)
    tid_ph = ",".join("?" * len(tids))
    member_hashes = [
        row[0]
        for row in conn.execute(
            f"SELECT DISTINCT hash FROM files WHERE tree_instance_id IN ({tid_ph}) "
            "AND hash IS NOT NULL AND missing_since_scan_id IS NULL",
            tids,
        ).fetchall()
    ]
    if not member_hashes:
        return 0

    conn.execute("DROP TABLE IF EXISTS sighting_verdicts")
    conn.execute(
        "CREATE TEMP TABLE sighting_verdicts "
        "(file_id INTEGER, hash BLOB, verdict TEXT, rule_id TEXT)"
    )
    mh_ph = ",".join("?" * len(member_hashes))
    # Deterministic scan order (WR-05): SQLite gives no stable row order without an
    # explicit ORDER BY, so for an object that is a member of MORE THAN ONE skip
    # tree the governing tree's confidence/input_digest would otherwise depend on
    # iteration order and drift across re-runs/vacuums (narrowing FR-C5). Order by
    # (hash, tree_instance_id) and pick the LOWEST governing tree id deterministically.
    sightings = conn.execute(
        f"SELECT id, hash, tree_instance_id FROM files "
        f"WHERE hash IN ({mh_ph}) AND missing_since_scan_id IS NULL "
        f"ORDER BY hash, tree_instance_id",
        member_hashes,
    ).fetchall()

    governing: dict[bytes, tuple] = {}
    governing_tid: dict[bytes, int] = {}
    verdict_rows: list[tuple] = []
    for file_id, h, tree_instance_id in sightings:
        if tree_instance_id in skip_trees:
            verdict = skip_trees[tree_instance_id][0]  # 'skip:<reason>'
            if h not in governing or tree_instance_id < governing_tid[h]:
                governing[h] = skip_trees[tree_instance_id]
                governing_tid[h] = tree_instance_id
        else:
            verdict = rules.KEEP
        verdict_rows.append((file_id, h, verdict, source))
    conn.executemany(
        "INSERT INTO sighting_verdicts(file_id, hash, verdict, rule_id) VALUES(?,?,?,?)",
        verdict_rows,
    )

    created_at = events.utc_now()
    class_rows: list[tuple] = []
    for h, keep_count, skip_pairs in conn.execute(rules.KEEP_DOMINANCE_SQL).fetchall():
        if keep_count and keep_count > 0:
            category = rules.KEEP
        else:
            reasons = {
                pair.split("|", 1)[0]
                for pair in (skip_pairs or "").split(";;")
                if pair
            }
            category = rules.skip(rules.reason_precedence(reasons))
        confidence = governing[h][1] if h in governing else None
        input_digest = governing[h][2] if h in governing else None
        class_rows.append((h, source, category, confidence, None, input_digest, created_at))

    for row in class_rows:
        conn.execute(SUPERSEDE_ON_PROMPT_CHANGE_SQL, (row[0], "disposition", source))
    conn.executemany(_DISPOSITION_LLM_UPSERT_SQL, class_rows)
    events.emit(
        conn,
        "classify-tier2-propagate",
        "disposition",
        {"objects": len(class_rows)},
    )
    conn.commit()
    return len(class_rows)
