"""FR-C9 ambiguous-tree selection + Q-18 batch packer (03-05 Task 1).

``batch.select_ambiguous_trees`` yields the M1-deferred default-keep tree set the
Tier-2 LLM must disposition: ``tree_instances`` that are NOT a forced-keep class
(``backup:time-machine`` / all-sensitive members, D3-04) and NOT already
confidently Tier-1-skipped. ``batch.pack_batches`` groups items so
``fixed + Σinput + reserved ≤ ctx×0.8`` with per-stage sizing (disposition
metadata-only batches larger; placement excerpt-bearing batches smaller, Q-18),
each carrying a stable resume key.
"""

from __future__ import annotations

import blake3

from diskarchiver.llm import batch
from diskarchiver.llm.protocol import Capabilities

_TS = "2026-07-07T00:00:00Z"


def _digest(label: str) -> bytes:
    return blake3.blake3(label.encode("utf-8")).digest()


def _add_tree(conn, *, root: str, kind: str, members, sensitive=(), skipped=()):
    """Seed a tree_instance on drive 1 with ``members`` = [(label, relpath, filekind)].

    ``sensitive`` = labels forced ``objects.sensitive=1``; ``skipped`` = labels
    given an approved ``skip:junk`` disposition row (so the tree is "already
    Tier-1-skipped"). Returns the new tree_instance id.
    """
    drive_id = conn.execute(
        "SELECT id FROM drives WHERE slug='m1-drive-01'"
    ).fetchone()[0]
    scan_id = conn.execute(
        "SELECT id FROM scans WHERE drive_id=? AND status='complete'", (drive_id,)
    ).fetchone()[0]
    total = 0
    for label, _relpath, _fk in members:
        size = 10_000
        total += size
        conn.execute(
            "INSERT INTO objects (hash, size, sensitive) VALUES (?,?,?) "
            "ON CONFLICT(hash) DO NOTHING",
            (_digest(label), size, 1 if label in sensitive else 0),
        )
    tree_id = conn.execute(
        "INSERT INTO tree_instances "
        "(drive_id, root_path, kind, tree_hash, member_count, total_bytes, max_mtime, incomplete) "
        "VALUES (?,?,?,?,?,?,?,0)",
        (drive_id, root, kind, blake3.blake3(root.encode()).digest(), len(members), total, _TS),
    ).lastrowid
    for label, relpath, fk in members:
        fid = conn.execute(
            "INSERT INTO files "
            "(drive_id, first_scan_id, scan_id, path, size, mtime, birthtime, hash, kind, flags) "
            "VALUES (?,?,?,?,?,?,?,?,?,0)",
            (drive_id, scan_id, scan_id, relpath, 10_000, _TS, _TS, _digest(label), fk),
        ).lastrowid
        conn.execute("UPDATE files SET tree_instance_id=? WHERE id=?", (tree_id, fid))
        if label in skipped:
            conn.execute(
                "INSERT INTO classifications "
                "(hash, stage, tier, source, category, confidence, input_digest, "
                "status, created_at) "
                "VALUES (?, 'disposition', 'rule', 'rule:junk', 'skip:junk', NULL, NULL, "
                "'approved', ?) ON CONFLICT(hash, stage, tier, source) DO NOTHING",
                (_digest(label), _TS),
            )
    conn.commit()
    return tree_id


def _roots(items) -> set[str]:
    return {i["root_path"] for i in items}


def test_selects_ambiguous_tree_excludes_forced_and_skipped(m1_catalog) -> None:
    ambiguous = _add_tree(
        m1_catalog,
        root="Scaffold",
        kind="project:generic",
        members=[("scaffold-a", "Scaffold/src/a.docx", "docs_office"),
                 ("scaffold-b", "Scaffold/src/b.docx", "docs_office")],
    )
    _add_tree(
        m1_catalog,
        root="Secrets",
        kind="project:generic",
        members=[("secret-a", "Secrets/vault.docx", "docs_office")],
        sensitive=("secret-a",),
    )
    _add_tree(
        m1_catalog,
        root="Junktree",
        kind="project:generic",
        members=[("junk-a", "Junktree/cache.docx", "docs_office")],
        skipped=("junk-a",),
    )

    items = batch.select_ambiguous_trees(m1_catalog)
    roots = _roots(items)

    assert "Scaffold" in roots  # the default-keep ambiguous tree IS selected
    assert "Backups.backupdb" not in roots  # TM tree filtered upstream (D3-04)
    assert "Secrets" not in roots  # all-sensitive tree filtered upstream (D3-04)
    assert "Junktree" not in roots  # already Tier-1-skipped tree excluded

    scaffold = next(i for i in items if i["root_path"] == "Scaffold")
    assert scaffold["tree_id"] == ambiguous
    assert scaffold["stage"] == "disposition"
    assert "excerpt" not in scaffold  # metadata-only, DD-2 (no content field)
    assert scaffold["member_count"] == 2


def test_pack_batches_respects_budget_and_per_stage_sizing() -> None:
    caps = Capabilities(max_context=8192)
    items = [
        {"id": f"obj-{n}", "directories": [f"dir/{n}"], "size": 1000, "mime": None, "exif": None}
        for n in range(6)
    ]

    disp = batch.pack_batches(items, caps, "disposition")
    place = batch.pack_batches(items, caps, "placement")

    budget = batch.context_budget(caps)
    for group in (*disp, *place):
        cost = batch.FIXED_PROMPT_TOKENS + sum(
            batch.estimate_item_tokens(i) for i in group["items"]
        )
        assert cost <= budget
        assert group["resume_key"]  # every batch carries a stable resume key

    # Same items → placement batches are SMALLER than disposition batches (Q-18:
    # placement carries the excerpt, disposition is metadata-only).
    max_disp = max(len(g["items"]) for g in disp)
    max_place = max(len(g["items"]) for g in place)
    assert max_place < max_disp
