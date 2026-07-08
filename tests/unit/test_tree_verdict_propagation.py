"""FR-C9 Tier-2 tree disposition + Q-20 keep-dominance propagation (03-05 Task 2).

``tree_verdict.classify_ambiguous_trees`` obtains the initial Tier-2 disposition
verdict for the M1-deferred ambiguous trees — metadata-only through the provider
(DD-2, no excerpt) — recording ONE ``stage='disposition' tier='llm'`` row per
tree with the FR-C4 keep-default (a below-threshold skip ⇒ keep + needs_review,
never a silent tree-skip). ``tree_verdict.propagate`` then DERIVES per-object
dispositions by reusing ``rules.KEEP_DOMINANCE_SQL`` (Pattern 5 / Q-20): all
sightings under a skip → skip; any outside/keep-worthy sighting → keep;
sensitive / Time Machine members → keep (absolute overrides).
"""

from __future__ import annotations

import inspect

import blake3

from diskarchiver.classify import tree_verdict
from diskarchiver.llm import prompt as prompt_mod
from diskarchiver.llm.protocol import Capabilities

_TS = "2026-07-07T00:00:00Z"


def _digest(label: str) -> bytes:
    return blake3.blake3(label.encode("utf-8")).digest()


def _tree_id_for(root: str) -> str:
    return "tree:" + blake3.blake3(root.encode()).hexdigest()


class ScriptedProvider:
    """A deterministic :class:`Provider` returning scripted verdicts keyed by item id."""

    def __init__(self, verdicts_by_id: dict, *, caps: Capabilities | None = None) -> None:
        self._v = verdicts_by_id
        self._caps = caps or Capabilities(
            max_context=8192, tokens_per_sec=100.0, enforces_grammar=True
        )
        self.seen_items: list[dict] = []

    def probe(self) -> Capabilities:
        return self._caps

    def classify_batch(self, items, prompt_version):
        out = []
        for it in items:
            self.seen_items.append(it)
            out.append(
                {"id": it["id"], "input_digest": it.get("input_digest"),
                 "verdict": self._v.get(it["id"])}
            )
        return out

    def estimate_run(self, items):
        return {"objects": len(list(items))}


def _skip_verdict(reason: str, confidence: float) -> dict:
    return {
        "rationale": "scripted skip",
        "disposition": "skip",
        "skip_reason": reason,
        "confidence": confidence,
        "needs_review": False,
    }


def _drive1(conn):
    return conn.execute("SELECT id FROM drives WHERE slug='m1-drive-01'").fetchone()[0]


def _scan1(conn, drive_id):
    return conn.execute(
        "SELECT id FROM scans WHERE drive_id=? AND status='complete'", (drive_id,)
    ).fetchone()[0]


def _add_object(conn, label, *, sensitive=0, size=10_000):
    conn.execute(
        "INSERT INTO objects (hash, size, sensitive) VALUES (?,?,?) "
        "ON CONFLICT(hash) DO NOTHING",
        (_digest(label), size, sensitive),
    )


def _add_file(conn, drive_id, scan_id, label, path, *, tree_id=None, kind="docs_office"):
    fid = conn.execute(
        "INSERT INTO files "
        "(drive_id, first_scan_id, scan_id, path, size, mtime, birthtime, hash, kind, flags) "
        "VALUES (?,?,?,?,?,?,?,?,?,0)",
        (drive_id, scan_id, scan_id, path, 10_000, _TS, _TS, _digest(label), kind),
    ).lastrowid
    if tree_id is not None:
        conn.execute("UPDATE files SET tree_instance_id=? WHERE id=?", (tree_id, fid))
    return fid


def _new_tree(conn, drive_id, root, kind="project:generic", member_count=1, total=10_000):
    return conn.execute(
        "INSERT INTO tree_instances "
        "(drive_id, root_path, kind, tree_hash, member_count, total_bytes, max_mtime, incomplete) "
        "VALUES (?,?,?,?,?,?,?,0)",
        (drive_id, root, kind, blake3.blake3(root.encode()).digest(), member_count, total, _TS),
    ).lastrowid


def _llm_disposition(conn, label_hash, source):
    return conn.execute(
        "SELECT category FROM classifications "
        "WHERE hash=? AND stage='disposition' AND tier='llm' AND source=?",
        (label_hash, source),
    ).fetchone()


# ── classify_ambiguous_trees ──────────────────────────────────────────────────


def test_classify_records_one_metadata_only_row_per_tree(m1_catalog) -> None:
    conn = m1_catalog
    d1 = _drive1(conn)
    s1 = _scan1(conn, d1)
    tid = _new_tree(conn, d1, "Scaffold", member_count=1)
    _add_object(conn, "sc-a")
    _add_file(conn, d1, s1, "sc-a", "Scaffold/a.docx", tree_id=tid)
    conn.commit()

    pv = prompt_mod.prompt_version(
        "disposition", prompt_mod.render_prompt("disposition", {}, []).system
    )
    provider = ScriptedProvider({_tree_id_for("Scaffold"): _skip_verdict("os", 0.99)})

    results = tree_verdict.classify_ambiguous_trees(conn, provider, "mock", pv, skip_threshold=0.9)

    # The provider saw a metadata-only tree item — NO excerpt/content field (DD-2).
    assert provider.seen_items
    assert all("excerpt" not in it for it in provider.seen_items)
    # Exactly one stage='disposition' tier='llm' row per tree, category skip:os (high conf).
    assert len(results) == 1
    (n,) = conn.execute(
        "SELECT COUNT(*) FROM classifications WHERE stage='disposition' AND tier='llm'"
    ).fetchone()
    assert n == 1
    tree_hash = blake3.blake3(b"Scaffold").digest()
    row = conn.execute(
        "SELECT category FROM classifications WHERE hash=? AND stage='disposition' AND tier='llm'",
        (tree_hash,),
    ).fetchone()
    assert row[0] == "skip:os"


def test_below_threshold_tree_skip_is_keep_needs_review(m1_catalog) -> None:
    conn = m1_catalog
    d1 = _drive1(conn)
    s1 = _scan1(conn, d1)
    tid = _new_tree(conn, d1, "Maybe", member_count=1)
    _add_object(conn, "mb-a")
    _add_file(conn, d1, s1, "mb-a", "Maybe/a.docx", tree_id=tid)
    conn.commit()

    pv = prompt_mod.prompt_version(
        "disposition", prompt_mod.render_prompt("disposition", {}, []).system
    )
    # confidence 0.4 is BELOW the 0.9 disposition-skip threshold.
    provider = ScriptedProvider({_tree_id_for("Maybe"): _skip_verdict("os", 0.4)})

    results = tree_verdict.classify_ambiguous_trees(conn, provider, "mock", pv, skip_threshold=0.9)

    assert len(results) == 1
    assert results[0]["needs_review"] is True
    tree_hash = blake3.blake3(b"Maybe").digest()
    row = conn.execute(
        "SELECT category FROM classifications WHERE hash=? AND stage='disposition' AND tier='llm'",
        (tree_hash,),
    ).fetchone()
    assert row[0] == "keep"  # keep-default: NEVER a silent tree-skip (FR-C4/D3-10)


# ── propagate (Q-20 keep-dominance) ───────────────────────────────────────────


def test_propagation_covers_all_keep_dominance_cases(m1_catalog) -> None:
    conn = m1_catalog
    d1 = _drive1(conn)
    s1 = _scan1(conn, d1)
    proj = _new_tree(conn, d1, "Proj", member_count=4, total=40_000)
    tm_tree = conn.execute(
        "SELECT id FROM tree_instances WHERE kind='backup:time-machine'"
    ).fetchone()[0]

    # (a) all-under-skip: only sighting is inside the skip tree.
    _add_object(conn, "po-only")
    _add_file(conn, d1, s1, "po-only", "Proj/only.docx", tree_id=proj)
    # (b) any-outside: also sighted outside the tree.
    _add_object(conn, "po-out")
    _add_file(conn, d1, s1, "po-out", "Proj/out.docx", tree_id=proj)
    _add_file(conn, d1, s1, "po-out", "elsewhere/out.docx", tree_id=None)
    # (c) sensitive member under skip → keep (absolute override).
    _add_object(conn, "po-sens", sensitive=1)
    _add_file(conn, d1, s1, "po-sens", "Proj/sens.docx", tree_id=proj)
    # (d) Time Machine member under skip → keep (absolute override).
    _add_object(conn, "po-tm")
    _add_file(conn, d1, s1, "po-tm", "Proj/tm.docx", tree_id=proj)
    _add_file(conn, d1, s1, "po-tm", "Backups.backupdb/Latest/tm.docx", tree_id=tm_tree)
    conn.commit()

    pv = prompt_mod.prompt_version(
        "disposition", prompt_mod.render_prompt("disposition", {}, []).system
    )
    provider = ScriptedProvider({_tree_id_for("Proj"): _skip_verdict("os", 0.99)})
    results = tree_verdict.classify_ambiguous_trees(conn, provider, "mock", pv, skip_threshold=0.9)
    source = results[0]["source"]

    tree_verdict.propagate(conn, source)

    assert _llm_disposition(conn, _digest("po-only"), source)[0] == "skip:os"
    assert _llm_disposition(conn, _digest("po-out"), source)[0] == "keep"
    assert _llm_disposition(conn, _digest("po-sens"), source)[0] == "keep"
    assert _llm_disposition(conn, _digest("po-tm"), source)[0] == "keep"

    # No MEMBER object carrying a keep-worthy/outside sighting is ever skipped
    # (the tree's own verdict row is keyed by tree_hash, not a member object).
    members = [_digest(x) for x in ("po-only", "po-out", "po-sens", "po-tm")]
    mh_ph = ",".join("?" * len(members))
    skipped = conn.execute(
        "SELECT COUNT(*) FROM classifications "
        f"WHERE stage='disposition' AND tier='llm' AND source=? AND category LIKE 'skip:%' "
        f"AND hash IN ({mh_ph})",
        (source, *members),
    ).fetchone()[0]
    assert skipped == 1  # only po-only


def test_propagate_reuses_keep_dominance_sql() -> None:
    # The implementation must REUSE rules.KEEP_DOMINANCE_SQL, not reimplement it.
    assert "KEEP_DOMINANCE_SQL" in inspect.getsource(tree_verdict.propagate)


def _propagated_row(conn, label_hash, source):
    return conn.execute(
        "SELECT category, confidence, input_digest FROM classifications "
        "WHERE hash=? AND stage='disposition' AND tier='llm' AND source=?",
        (label_hash, source),
    ).fetchone()


def test_multi_tree_member_confidence_is_deterministic(m1_catalog) -> None:
    # WR-05: an object that is a member of MORE THAN ONE skip tree must get a
    # STABLE confidence/input_digest on the propagated row — governed by the lowest
    # tree id, never SQLite row-iteration order (which has no guaranteed stability
    # without ORDER BY). Otherwise a re-run could record a different (still
    # keep-dominated) confidence/input_digest, narrowing FR-C5 idempotency.
    conn = m1_catalog
    d1 = _drive1(conn)
    s1 = _scan1(conn, d1)
    # TreeAlpha is inserted first, so it has the LOWER tree_instance_id.
    alpha = _new_tree(conn, d1, "TreeAlpha", member_count=1)
    beta = _new_tree(conn, d1, "TreeBeta", member_count=1)
    assert alpha < beta
    # One object sighted under BOTH skip trees and nowhere else → all-under-skip.
    _add_object(conn, "mm")
    _add_file(conn, d1, s1, "mm", "TreeAlpha/mm.docx", tree_id=alpha)
    _add_file(conn, d1, s1, "mm", "TreeBeta/mm.docx", tree_id=beta)
    conn.commit()

    pv = prompt_mod.prompt_version(
        "disposition", prompt_mod.render_prompt("disposition", {}, []).system
    )
    # Distinct confidences (both above the 0.9 skip threshold) so the governing
    # tree is observable; distinct tree items give distinct input_digests.
    provider = ScriptedProvider(
        {
            _tree_id_for("TreeAlpha"): _skip_verdict("os", 0.91),
            _tree_id_for("TreeBeta"): _skip_verdict("os", 0.99),
        }
    )
    results = tree_verdict.classify_ambiguous_trees(
        conn, provider, "mock", pv, skip_threshold=0.9
    )
    source = results[0]["source"]
    by_tree = {r["tree_id"]: r for r in results}
    alpha_conf = by_tree[alpha]["confidence"]
    alpha_digest = by_tree[alpha]["input_digest"]
    assert alpha_conf == 0.91
    assert by_tree[beta]["confidence"] == 0.99

    tree_verdict.propagate(conn, source)
    row = _propagated_row(conn, _digest("mm"), source)
    assert row[0].startswith("skip:")  # all-under-skip → skip:os
    # Governed by the LOWEST tree id (TreeAlpha), deterministically — not the
    # first row SQLite happened to return.
    assert row[1] == alpha_conf
    assert row[2] == alpha_digest

    # Re-run reproduces the byte-identical confidence/input_digest (FR-C5).
    tree_verdict.propagate(conn, source)
    assert _propagated_row(conn, _digest("mm"), source) == row
