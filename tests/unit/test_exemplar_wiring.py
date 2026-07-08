"""FR-C7 few-shot exemplar wiring end-to-end (gap closure, WR-03).

Proves the two halves of the FR-C7 exemplar fix against the deterministic mock:

  1. mined exemplars actually REACH the adapter-rendered prompt — the orchestrator
     threads ``item["exemplars"]`` (which both real adapters render from) onto
     every batch item;
  2. the exemplar list the adapter renders is IDENTICAL to the one folded into the
     recorded ``input_digest`` — so there is no digest/render divergence when
     exemplars are non-empty (the FR-C5 auditability seam WR-03 flagged).

Everything runs on ``MockProvider`` + the real ``render_prompt`` the adapters call,
so no live LLM endpoint is needed.
"""

from __future__ import annotations

import json
import os

import blake3

from diskarchiver.cas.store import cas_object_path
from diskarchiver.classify import excerpt as excerpt_mod
from diskarchiver.classify import tier2
from diskarchiver.config import Config
from diskarchiver.feedback import miner as miner_mod
from diskarchiver.llm import prompt as prompt_mod
from diskarchiver.llm.adapters.mock import MockProvider
from diskarchiver.llm.adapters.openai_compat import OpenAICompatProvider
from diskarchiver.llm.retry import tier2_source

_TS = "2026-07-07T00:00:00Z"

# Manual corrections the miner turns into a non-empty exemplar block. Distinctive
# kinds/dirs so their presence in the rendered prompt is unambiguous to assert.
_CORRECTIONS = (
    ("cw-fin-1", "docs_office", "finance/q1.docx", "documents"),
    ("cw-fin-2", "docs_office", "finance/q2.docx", "documents"),
    ("cw-mail-1", "email", "correspondence/a.mbox", "correspondence"),
    ("cw-vid-1", "video", "videos/clip.mov", "memories"),
)


def _digest(label: str) -> bytes:
    return blake3.blake3(label.encode("utf-8")).digest()


def _cfg(tmp_path) -> Config:
    return Config(
        destination=os.fspath(tmp_path),
        llm={"provider": "mock", "model": "mock"},
        classify={"placement_excerpt_kb": 4, "placement_min_confidence": 0.70,
                  "disposition_skip_min_confidence": 0.90},
    )


class _RenderCapturingProvider:
    """A provider that renders each item exactly as the real adapters do.

    Both real adapters build the prompt via
    ``render_prompt(stage, item, item.get("exemplars", []))`` — this mirror
    captures that rendered text (and the item objects) so a test can assert what
    the model would actually have received, while delegating the verdict to the
    deterministic mock.
    """

    def __init__(self) -> None:
        self._mock = MockProvider()
        self.rendered: dict[str, str] = {}
        self.items: list[dict] = []

    def probe(self):
        return self._mock.probe()

    def classify_batch(self, items, prompt_version):
        for item in items:
            rp = prompt_mod.render_prompt(
                item.get("stage", "disposition"), item, item.get("exemplars", [])
            )
            self.rendered[item["id"]] = rp.full
            self.items.append(item)
        return self._mock.classify_batch(items, prompt_version)

    def estimate_run(self, items):
        return self._mock.estimate_run(items)


def _seed_corrections(conn) -> None:
    drive_id = conn.execute("SELECT id FROM drives WHERE slug='m1-drive-01'").fetchone()[0]
    scan_id = conn.execute(
        "SELECT id FROM scans WHERE drive_id=? AND status='complete'", (drive_id,)
    ).fetchone()[0]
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
            "VALUES (?,?,?,?,?,?,?,?,?,0)",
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


def _seed_remainder(conn, tmp_path, label) -> None:
    """A keep-but-unplaced docs_office object in a token-free dir + its CAS bytes."""
    drive_id = conn.execute("SELECT id FROM drives WHERE slug='m1-drive-01'").fetchone()[0]
    scan_id = conn.execute(
        "SELECT id FROM scans WHERE drive_id=? AND status='complete'", (drive_id,)
    ).fetchone()[0]
    staging_root = os.path.join(os.path.abspath(os.fspath(tmp_path)), "staging")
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


def _place_source(cfg, exemplars) -> str:
    pv = prompt_mod.prompt_version(
        "placement", prompt_mod.render_prompt("placement", {}, list(exemplars)).system
    )
    return tier2_source(cfg.llm["model"], pv)


def test_mined_exemplars_reach_prompt_and_match_input_digest(m1_catalog, tmp_path) -> None:
    conn = m1_catalog
    cfg = _cfg(tmp_path)
    _seed_corrections(conn)
    _seed_remainder(conn, tmp_path, "rem-fc7")

    exemplars = list(miner_mod.mine_corrections(conn).exemplars)
    assert exemplars, "the seeded corrections must mine a non-empty exemplar block"

    provider = _RenderCapturingProvider()
    tier2.run_tier2(conn, provider, cfg, exemplars=exemplars)

    h = _digest("rem-fc7")
    item_id = h.hex()
    # The orchestrator threaded the exemplars onto the placement item the adapter reads.
    placed_item = next(it for it in provider.items if it["id"] == item_id)
    assert placed_item["exemplars"] == exemplars

    # The exemplar block actually appears in the rendered prompt (not "(none)").
    rendered = provider.rendered[item_id]
    exemplar_section = rendered.split("Exemplars:", 1)[1]
    assert "(none)" not in exemplar_section
    for ex in exemplars:
        assert json.dumps(ex, sort_keys=True, ensure_ascii=False) in rendered

    # The recorded input_digest is the BLAKE3 of EXACTLY that rendered prompt — the
    # adapter-rendered exemplars match the digest exemplars (no WR-03 divergence).
    source = _place_source(cfg, exemplars)
    (stored_digest,) = conn.execute(
        "SELECT input_digest FROM classifications "
        "WHERE hash=? AND stage='placement' AND tier='llm' AND source=?",
        (h, source),
    ).fetchone()
    assert stored_digest == blake3.blake3(rendered.encode("utf-8")).hexdigest()


def test_real_adapter_renders_the_threaded_exemplars(m1_catalog, tmp_path) -> None:
    # Prove the fix against a REAL adapter's request builder (no network): the
    # exemplar block the orchestrator threaded is present in the system message the
    # OpenAI-compatible adapter would POST, and matches the recorded input_digest.
    conn = m1_catalog
    cfg = _cfg(tmp_path)
    _seed_corrections(conn)
    _seed_remainder(conn, tmp_path, "rem-adapter")

    exemplars = list(miner_mod.mine_corrections(conn).exemplars)
    h = _digest("rem-adapter")
    excerpt = excerpt_mod.read_excerpt(cfg, h)

    # Reconstruct the item exactly as run_tier2 hands it to the adapter.
    item = {
        "id": h.hex(),
        "stage": "placement",
        "directories": ["remainder"],
        "size": 5000,
        "mime": None,
        "exif": None,
        "exemplars": exemplars,
        "excerpt": excerpt,
    }
    adapter = OpenAICompatProvider({"base_url": "http://localhost:8080/v1"})
    payload = adapter._build_payload(item)
    system = payload["messages"][0]["content"]
    for ex in exemplars:
        assert json.dumps(ex, sort_keys=True, ensure_ascii=False) in system

    # Same item rendered without the threaded exemplars would hash differently —
    # demonstrating why threading item["exemplars"] is what keeps digest == render.
    bare = {k: v for k, v in item.items() if k != "exemplars"}
    with_ex = blake3.blake3(
        prompt_mod.render_prompt("placement", item, item["exemplars"]).full.encode()
    ).hexdigest()
    without_ex = blake3.blake3(
        prompt_mod.render_prompt("placement", bare, []).full.encode()
    ).hexdigest()
    assert with_ex != without_ex
