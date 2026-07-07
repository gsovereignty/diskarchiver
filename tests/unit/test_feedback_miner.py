"""FR-C7 correction miner: exemplars + candidate Tier-1 rules (03-07 Task 2).

The miner is a READ-ONLY query over ``classifications WHERE tier='manual'`` (human
corrections). It produces (a) a capped (3–8), coverage-balanced, DETERMINISTIC
exemplar block for the ``llm/prompt`` exemplar slot — so it hashes stably into
``prompt_version`` — and (b) CANDIDATE Tier-1 rules mined from recurring
corrections, returned as PROPOSALS only (§8.6.1, T-3-SC): never auto-written to
``categories.toml``, and the miner mutates nothing on disk.
"""

from __future__ import annotations

import os

import blake3

from diskarchiver.feedback import miner
from diskarchiver.feedback.miner import CandidateRule
from diskarchiver.llm import prompt as prompt_mod

_TS = "2026-07-07T00:00:00Z"

# (label, kind, path, corrected_bucket) — 10 manual placement corrections spanning
# four buckets; 'documents' deliberately dominates (6) so round-robin balancing is
# observable, and 'finance'/'docs_office' recur so a candidate rule is minable.
_CORRECTIONS = (
    ("c-fin-1", "docs_office", "finance/q1.docx", "documents"),
    ("c-fin-2", "docs_office", "finance/q2.docx", "documents"),
    ("c-fin-3", "docs_office", "finance/q3.docx", "documents"),
    ("c-tax-1", "docs_text_pdf_ebook", "tax/return.pdf", "documents"),
    ("c-inv-1", "docs_office", "invoices/inv.xlsx", "documents"),
    ("c-inv-2", "docs_office", "invoices/inv2.xlsx", "documents"),
    ("c-mail-1", "email", "correspondence/family.mbox", "correspondence"),
    ("c-vid-1", "video", "videos/birthday.mov", "memories"),
    ("c-vid-2", "video", "videos/wedding.mov", "memories"),
    ("c-zip-1", "archives", "archives/old.zip", "library"),
)


def _digest(label: str) -> bytes:
    return blake3.blake3(label.encode("utf-8")).digest()


def _seed_corrections(conn) -> None:
    """Insert manual placement corrections + their backing objects/files."""
    device_id = conn.execute(
        "INSERT INTO devices (slug, physical_desc, created_at, updated_at) VALUES (?,?,?,?)",
        ("fb-dev", "synthetic feedback device", _TS, _TS),
    ).lastrowid
    drive_id = conn.execute(
        "INSERT INTO drives (device_id, slug, media_kind, created_at, updated_at) "
        "VALUES (?,?,?,?,?)",
        (device_id, "fb-drive-01", "flash", _TS, _TS),
    ).lastrowid
    scan_id = conn.execute(
        "INSERT INTO scans (drive_id, started_at, finished_at, status, tool_version) "
        "VALUES (?,?,?,?,?)",
        (drive_id, _TS, _TS, "complete", "fixture"),
    ).lastrowid
    for label, kind, path, bucket in _CORRECTIONS:
        h = _digest(label)
        conn.execute(
            "INSERT INTO objects (hash, size, sensitive) VALUES (?,?,0) "
            "ON CONFLICT(hash) DO NOTHING",
            (h, 4096),
        )
        conn.execute(
            "INSERT INTO files "
            "(drive_id, first_scan_id, scan_id, path, size, mtime, birthtime, hash, kind, flags) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0)",
            (drive_id, scan_id, scan_id, path, 4096, _TS, _TS, h, kind),
        )
        conn.execute(
            "INSERT INTO classifications "
            "(hash, stage, tier, source, category, dest_suggestion, confidence, "
            "input_digest, status, created_at) "
            "VALUES (?, 'placement', 'manual', 'manual', ?, ?, NULL, NULL, 'approved', ?)",
            (h, bucket, bucket, _TS),
        )
    conn.commit()


# ── exemplars: cap, determinism, coverage balance ─────────────────────────────


def test_exemplar_set_is_capped_and_coverage_balanced(tmp_catalog) -> None:
    _seed_corrections(tmp_catalog)
    mined = miner.mine_corrections(tmp_catalog)

    assert len(mined.exemplars) <= 8  # never exceeds the cap (3–8 slots)
    buckets = {ex["category"] for ex in mined.exemplars}
    # All four corrected buckets are represented — 'documents' (6 corrections) does
    # NOT crowd the block out (round-robin balancing across buckets).
    assert buckets == {"documents", "correspondence", "memories", "library"}
    doc_count = sum(1 for ex in mined.exemplars if ex["category"] == "documents")
    assert doc_count < 6  # capped by round-robin, not all six documents corrections


def test_exemplar_set_is_deterministic(tmp_catalog) -> None:
    _seed_corrections(tmp_catalog)
    first = miner.mine_corrections(tmp_catalog).exemplars
    second = miner.mine_corrections(tmp_catalog).exemplars
    assert first == second  # identical for a fixed correction set


def test_injected_exemplars_change_prompt_version(tmp_catalog) -> None:
    _seed_corrections(tmp_catalog)
    exemplars = list(miner.mine_corrections(tmp_catalog).exemplars)
    baseline = prompt_mod.prompt_version(
        "placement", prompt_mod.render_prompt("placement", {}, []).system
    )
    with_exemplars = prompt_mod.prompt_version(
        "placement", prompt_mod.render_prompt("placement", {}, exemplars).system
    )
    assert with_exemplars != baseline  # exemplars hash into prompt_version by design


# ── candidate rules: proposals only, human-gated ──────────────────────────────


def test_candidate_rules_are_proposals_with_support(tmp_catalog) -> None:
    _seed_corrections(tmp_catalog)
    mined = miner.mine_corrections(tmp_catalog)

    assert all(isinstance(r, CandidateRule) for r in mined.candidate_rules)
    assert all(r.support >= 2 for r in mined.candidate_rules)
    # The recurring docs_office→documents kind correction and finance→documents
    # path correction are both proposed.
    signals = {(r.signal, r.category) for r in mined.candidate_rules}
    assert ("kind:docs_office", "documents") in signals
    assert ("path:finance", "documents") in signals


def test_miner_writes_nothing_to_disk_or_config(tmp_catalog) -> None:
    _seed_corrections(tmp_catalog)
    pack = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(prompt_mod.__file__)))), "config", "categories.toml")
    before_mtime = os.path.getmtime(pack)
    before_rows = tmp_catalog.execute("SELECT COUNT(*) FROM classifications").fetchone()[0]

    miner.mine_corrections(tmp_catalog)

    assert os.path.getmtime(pack) == before_mtime  # categories.toml untouched
    after_rows = tmp_catalog.execute("SELECT COUNT(*) FROM classifications").fetchone()[0]
    assert after_rows == before_rows  # no classifications written (read-only)
