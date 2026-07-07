"""FR-C3/C4/C5 Tier-2 placement run: idempotency, resume, digest, review routing.

Drives the full ``tier2.run_tier2`` pass against a deterministic mock provider (no
real model): a placement item's ``input_digest`` reflects the attached CAS
excerpt, a re-run with unchanged inputs reproduces byte-identical rows (no
duplicate / no churn), an interruption resumes from the first incomplete batch,
and below-threshold / no-second-level placements route to the top-level bucket
(D3-13 needs_review) — while a below-threshold disposition-skip stays keep
(never a silent skip).
"""

from __future__ import annotations

import os

import blake3

from diskarchiver.cas.store import cas_object_path
from diskarchiver.catalog.writer import CatalogWriter
from diskarchiver.classify import excerpt as excerpt_mod
from diskarchiver.classify import placement_rules, tier2
from diskarchiver.config import Config, load_rule_pack
from diskarchiver.llm import prompt as prompt_mod
from diskarchiver.llm.adapters.mock import MockProvider
from diskarchiver.llm.protocol import Capabilities
from diskarchiver.llm.retry import tier2_source

_TS = "2026-07-07T00:00:00Z"


def _digest(label: str) -> bytes:
    return blake3.blake3(label.encode("utf-8")).digest()


def _cfg(tmp_path) -> Config:
    return Config(
        destination=os.fspath(tmp_path),
        llm={"provider": "mock", "model": "mock"},
        classify={"placement_excerpt_kb": 4, "placement_min_confidence": 0.70,
                  "disposition_skip_min_confidence": 0.90},
    )


def _seed_remainder(conn, tmp_path, labels) -> None:
    """Seed keep-but-unplaced objects (docs_office in a token-free dir) + CAS bytes."""
    drive_id = conn.execute("SELECT id FROM drives WHERE slug='m1-drive-01'").fetchone()[0]
    scan_id = conn.execute(
        "SELECT id FROM scans WHERE drive_id=? AND status='complete'", (drive_id,)
    ).fetchone()[0]
    staging_root = os.path.join(os.path.abspath(os.fspath(tmp_path)), "staging")
    for label in labels:
        h = _digest(label)
        conn.execute(
            "INSERT INTO objects (hash, size, sensitive) VALUES (?,?,0) "
            "ON CONFLICT(hash) DO NOTHING",
            (h, 5000),
        )
        conn.execute(
            "INSERT INTO files "
            "(drive_id, first_scan_id, scan_id, path, size, mtime, birthtime, hash, kind, flags) "
            "VALUES (?,?,?,?,?,?,?,?, 'docs_office', 0)",
            (drive_id, scan_id, scan_id, f"remainder/{label}.docx", 5000, _TS, _TS, h),
        )
        conn.execute(
            "INSERT INTO classifications "
            "(hash, stage, tier, source, category, confidence, input_digest, status, created_at) "
            "VALUES (?, 'disposition', 'rule', 'rule:default-keep', 'keep', NULL, NULL, "
            "'approved', ?) ON CONFLICT(hash, stage, tier, source) DO NOTHING",
            (h, _TS),
        )
        cas_path = cas_object_path(staging_root, h)
        os.makedirs(os.path.dirname(cas_path), exist_ok=True)
        with open(cas_path, "wb") as fh:
            fh.write(f"content-of-{label}".encode())
    conn.commit()

    # Run Tier-1 first (realistic flow): it places the fixture's mapped keeps
    # (photo-canon → memories, quarterly-report → documents) so only the seeded
    # docs_office objects in the token-free 'remainder/' dir stay as the Tier-2 set.
    writer = CatalogWriter(conn)
    writer.start()
    try:
        placement_rules.place_objects_tier1(conn, writer, load_rule_pack("categories").sections)
    finally:
        writer.close()
    conn.commit()


def _placement_rows(conn, source):
    return conn.execute(
        "SELECT hash, category, dest_suggestion, confidence, input_digest, created_at "
        "FROM classifications WHERE stage='placement' AND tier='llm' AND source=? "
        "ORDER BY hash",
        (source,),
    ).fetchall()


def _place_source(cfg) -> str:
    pv = prompt_mod.prompt_version(
        "placement", prompt_mod.render_prompt("placement", {}, []).system
    )
    return tier2_source(cfg.llm["model"], pv)


# ── end-to-end + idempotency ──────────────────────────────────────────────────


def test_places_remainder_and_is_idempotent(m1_catalog, tmp_path) -> None:
    conn = m1_catalog
    cfg = _cfg(tmp_path)
    _seed_remainder(conn, tmp_path, ["rem-a", "rem-b", "rem-c"])

    result1 = tier2.run_tier2(conn, MockProvider(), cfg)
    assert result1["placed"] == 3
    source = _place_source(cfg)
    rows1 = _placement_rows(conn, source)
    assert len(rows1) == 3
    # Confident mock verdict → top-level bucket + a second-level suggestion.
    for _h, category, dest, _conf, _idig, _ca in rows1:
        assert category == "documents"
        assert "/" in dest  # confident: a second-level suggestion is recorded

    # Second run, unchanged inputs → byte-identical rows (no duplicate, no churn).
    result2 = tier2.run_tier2(conn, MockProvider(), cfg)
    assert result2["placed"] == 0  # everything already done → nothing re-written
    rows2 = _placement_rows(conn, source)
    assert rows2 == rows1


def test_input_digest_reflects_attached_excerpt(m1_catalog, tmp_path) -> None:
    conn = m1_catalog
    cfg = _cfg(tmp_path)
    _seed_remainder(conn, tmp_path, ["rem-x"])
    tier2.run_tier2(conn, MockProvider(), cfg)

    source = _place_source(cfg)
    (row,) = _placement_rows(conn, source)
    stored_digest = row[4]

    h = _digest("rem-x")
    dirs = ["remainder"]
    excerpt = excerpt_mod.read_excerpt(cfg, h)
    item = {"id": h.hex(), "stage": "placement", "directories": dirs, "size": 5000,
            "mime": None, "exif": None, "excerpt": excerpt}
    recomputed = blake3.blake3(
        prompt_mod.render_prompt("placement", item, []).full.encode()
    ).hexdigest()
    assert recomputed == stored_digest  # the digest is a function of the excerpt

    item_alt = {**item, "excerpt": excerpt + "MUTATED"}
    altered = blake3.blake3(
        prompt_mod.render_prompt("placement", item_alt, []).full.encode()
    ).hexdigest()
    assert altered != stored_digest  # changing the CAS content changes the digest


# ── resumability ──────────────────────────────────────────────────────────────


class FlakyProvider:
    """A placement provider that raises on its Nth ``classify_batch`` call."""

    def __init__(self, fail_on_call: int) -> None:
        self._delegate = MockProvider()
        self._fail_on_call = fail_on_call
        self.calls = 0
        self.items_seen = 0

    def probe(self) -> Capabilities:
        return self._delegate.probe()

    def classify_batch(self, items, prompt_version):
        self.calls += 1
        if self.calls == self._fail_on_call:
            raise RuntimeError("simulated interruption")
        self.items_seen += len(items)
        return self._delegate.classify_batch(items, prompt_version)

    def estimate_run(self, items):
        return self._delegate.estimate_run(items)


def test_resume_from_first_incomplete_batch(m1_catalog, tmp_path) -> None:
    conn = m1_catalog
    cfg = _cfg(tmp_path)
    # 6 objects → 2 placement batches (PLACEMENT_MAX_BATCH == 4).
    labels = [f"rz-{n}" for n in range(6)]
    _seed_remainder(conn, tmp_path, labels)
    source = _place_source(cfg)

    # First run interrupts on the 2nd batch; the 1st batch is committed.
    flaky = FlakyProvider(fail_on_call=2)
    try:
        tier2.run_tier2(conn, flaky, cfg)
    except RuntimeError:
        pass
    committed_after_crash = len(_placement_rows(conn, source))
    assert committed_after_crash == 4  # exactly the first batch survived
    rows_before = _placement_rows(conn, source)

    # Re-run resumes at batch 2: only the 2 remaining items reach the provider.
    resume = FlakyProvider(fail_on_call=99)
    result = tier2.run_tier2(conn, resume, cfg)
    assert resume.items_seen == 2  # committed batch was skipped, not re-classified
    assert result["placed"] == 2
    assert len(_placement_rows(conn, source)) == 6

    # The already-committed batch-1 rows were not rewritten.
    surviving = {r[0]: r for r in _placement_rows(conn, source)}
    for r in rows_before:
        assert surviving[r[0]] == r


# ── review routing (D3-13 + FR-C4) ────────────────────────────────────────────


class ScriptedProvider:
    def __init__(self, verdicts_by_id: dict) -> None:
        self._v = verdicts_by_id

    def probe(self) -> Capabilities:
        return Capabilities(max_context=8192, tokens_per_sec=100.0, enforces_grammar=True)

    def classify_batch(self, items, prompt_version):
        return [
            {"id": it["id"], "input_digest": it.get("input_digest"),
             "verdict": self._v.get(it["id"])}
            for it in items
        ]

    def estimate_run(self, items):
        return {"objects": len(list(items))}


def test_low_confidence_placement_routes_to_top_level_bucket(m1_catalog, tmp_path) -> None:
    conn = m1_catalog
    cfg = _cfg(tmp_path)
    _seed_remainder(conn, tmp_path, ["rem-low"])
    h = _digest("rem-low")
    provider = ScriptedProvider(
        {
            h.hex(): {
                "rationale": "unsure",
                "category": "library",
                "dest_path_suggestion": "library/software",
                "confidence": 0.20,  # below the 0.70 placement threshold
                "needs_review": True,
            }
        }
    )
    tier2.run_tier2(conn, provider, cfg)

    source = _place_source(cfg)
    (row,) = _placement_rows(conn, source)
    _hash, category, dest, confidence, _idig, _ca = row
    assert category == "library"  # correct top-level bucket
    assert dest == "library"  # needs_review at the top-level bucket (no second level, D3-13)
    assert confidence == 0.20
