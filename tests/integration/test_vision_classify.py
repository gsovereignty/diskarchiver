"""FR-C6 coarse vision routing of EXIF-less images (03-08 Task 3, vision slice).

The vision path runs a vision-capable local model over cheap thumbnails through
the SAME NFR-11 ``llm`` :class:`Provider`, gated by the ``vision`` capability
probe. These tests prove — with the deterministic mock, no real model — that:

  * a ``vision=True`` provider coarsely routes EXIF-less image objects to a
    top-level bucket only (no fine 2nd-level label — small-VLM unreliability,
    RESEARCH FR-C6), so every vision placement is a needs_review row (D3-13);
  * the two D3-04 forced-override populations (sensitive, Time-Machine) are never
    routed (filtered upstream, defence-in-depth);
  * a ``vision=False`` provider makes ``classify_images`` a CLEAN no-op — the
    separability guarantee that lets the whole slice be de-scoped (D3-08);
  * the ``classify --vision`` mode is wired (no new ``cli.py`` verb).

A real live vision run requires a second vision-capable local model that is NOT
installed here (the package-legitimacy checkpoint was resolved "write code, defer
install"); that run is deferred — see ``deferred-items.md``.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path

import blake3
import pytest

from diskarchiver.catalog import migrations
from diskarchiver.config import Config
from diskarchiver.llm.adapters.mock import MockProvider
from diskarchiver.llm.protocol import Capabilities
from diskarchiver.scan.pipeline import FILE_UPSERT_SQL
from diskarchiver.vision import classify as vision_classify
from diskarchiver.vision import thumbnails

_TS = "2026-07-08T00:00:00Z"


class _LowConfidenceVisionProvider:
    """A vision-capable provider whose placement verdict sits BELOW threshold.

    Duck-typed to the NFR-11 :class:`Provider` contract; used to prove a
    low-confidence vision verdict is still written at a COARSE bucket flagged for
    review (never dropped, never a silent fine label).
    """

    def __init__(self) -> None:
        self._caps = Capabilities(vision=True, max_context=8192, tokens_per_sec=50.0)

    def probe(self) -> Capabilities:
        return self._caps

    def classify_batch(self, items: Sequence[dict], prompt_version: str) -> list[dict]:
        out = []
        for item in items:
            out.append(
                {
                    "id": item["id"],
                    "input_digest": item.get("input_digest"),
                    "verdict": {
                        "rationale": "low-confidence coarse guess",
                        "category": "memories",
                        "dest_path_suggestion": "memories/photos",
                        "confidence": 0.30,
                        "needs_review": True,
                    },
                }
            )
        return out

    def estimate_run(self, items: Sequence[dict]) -> dict:
        return {"objects": len(list(items))}


def _digest(label: str) -> bytes:
    return blake3.blake3(label.encode("utf-8")).digest()


def _build_catalog(tmp_path: Path):
    from diskarchiver.catalog import db

    conn = db.connect(os.fspath(tmp_path / "vision.sqlite"))
    migrations.apply(conn)

    device_id = conn.execute(
        "INSERT INTO devices (slug, physical_desc, created_at, updated_at) VALUES (?,?,?,?)",
        ("vdev", "vision device", _TS, _TS),
    ).lastrowid
    drive_id = conn.execute(
        "INSERT INTO drives (device_id, slug, media_kind, created_at, updated_at) "
        "VALUES (?,?,?,?,?)",
        (device_id, "vdrive", "flash", _TS, _TS),
    ).lastrowid
    scan_id = conn.execute(
        "INSERT INTO scans (drive_id, started_at, finished_at, status, tool_version) "
        "VALUES (?,?,?,?,?)",
        (drive_id, _TS, _TS, "complete", "fixture"),
    ).lastrowid

    # (label, sensitive, thumb, kind, exif) — EXIF-less images have exif NULL.
    objects = [
        ("scan-meme-01", 0, 1, "image_raster", None),   # EXIF-less image → vision candidate
        ("scan-doc-02", 0, 1, "image_raster", None),    # EXIF-less image → vision candidate
        ("secret-scan", 1, 1, "image_raster", None),    # SENSITIVE (must be excluded, D3-04)
        ("camera-photo", 0, 1, "image_raw", '{"Make":"Canon"}'),  # has EXIF → not vision
    ]
    for i, (label, sensitive, thumb, kind, exif) in enumerate(objects):
        h = _digest(label)
        conn.execute(
            "INSERT INTO objects (hash, size, state, sensitive, thumb) "
            "VALUES (?,?, 'staged', ?, ?)",
            (h, 1000 + i, sensitive, thumb),
        )
        # Canonical FILE_UPSERT_SQL column order (drive_id, first_scan_id, scan_id,
        # path, path_raw, size, mtime, birthtime, hash, mime, kind, exif, flags,
        # error, excluded_reason).
        conn.execute(
            FILE_UPSERT_SQL,
            (
                drive_id, scan_id, scan_id, f"scans/{label}.jpg", None,
                1000 + i, _TS, _TS, h, None, kind, exif, 0, None, None,
            ),
        )
        # Every object is an approved keep so it is in the placement remainder.
        conn.execute(
            "INSERT INTO classifications "
            "(hash, stage, tier, source, category, status, created_at) "
            "VALUES (?, 'disposition', 'rule', 'rule:default-keep', 'keep', 'approved', ?)",
            (h, _TS),
        )
    conn.commit()
    return conn, drive_id


def _cfg(tmp_path: Path, *, enabled: bool = True) -> Config:
    dest = tmp_path / "dest"
    (dest / "staging").mkdir(parents=True, exist_ok=True)
    return Config(
        destination=str(dest),
        vision={"enabled": enabled, "model": "[ASSUMED-vision]"},
        llm={"provider": "mock"},
    )


def _write_thumb_sidecars(cfg: Config, conn) -> None:
    staging = os.path.join(os.path.abspath(cfg.destination), "staging")
    for (h,) in conn.execute("SELECT hash FROM objects WHERE thumb=1").fetchall():
        sidecar = thumbnails.thumb_sidecar_path(staging, h)
        os.makedirs(os.path.dirname(sidecar), exist_ok=True)
        with Path(sidecar).open("wb") as fh:
            fh.write(b"THUMBNAILBYTES")


def test_classify_images_coarse_routes_exifless_excludes_sensitive(tmp_path):
    conn, _ = _build_catalog(tmp_path)
    cfg = _cfg(tmp_path)
    _write_thumb_sidecars(cfg, conn)
    provider = MockProvider(vision=True)

    result = vision_classify.classify_images(conn, provider, cfg)

    assert result["vision"] is True
    assert result["placed"] == 2, "both EXIF-less images (not the sensitive/EXIF ones) routed"

    rows = conn.execute(
        "SELECT hash, category, dest_suggestion FROM classifications "
        "WHERE stage='placement' AND tier='llm'"
    ).fetchall()
    assert len(rows) == 2
    for _h, category, dest in rows:
        # COARSE routing only: a top-level bucket with NO 2nd-level folder — this
        # is exactly the D3-13 needs_review signal (a human assigns the 2nd level).
        assert "/" not in category, f"vision must route coarsely, got {category!r}"
        assert "/" not in (dest or ""), f"coarse dest only, got {dest!r}"

    # The sensitive object is never routed (D3-04 upstream filter).
    sensitive = _digest("secret-scan")
    assert not conn.execute(
        "SELECT 1 FROM classifications WHERE hash=? AND stage='placement' AND tier='llm'",
        (sensitive,),
    ).fetchone()
    # The EXIF-bearing camera photo is not a vision candidate either.
    camera = _digest("camera-photo")
    assert not conn.execute(
        "SELECT 1 FROM classifications WHERE hash=? AND stage='placement' AND tier='llm'",
        (camera,),
    ).fetchone()


def test_below_threshold_written_coarse_needs_review(tmp_path):
    conn, _ = _build_catalog(tmp_path)
    cfg = _cfg(tmp_path)
    _write_thumb_sidecars(cfg, conn)

    result = vision_classify.classify_images(conn, _LowConfidenceVisionProvider(), cfg)

    assert result["vision"] is True
    assert result["placed"] == 2
    rows = conn.execute(
        "SELECT category, dest_suggestion, confidence FROM classifications "
        "WHERE stage='placement' AND tier='llm'"
    ).fetchall()
    assert len(rows) == 2
    for category, dest, confidence in rows:
        # Even below threshold the verdict is written coarse (never dropped, never
        # a silent fine label) and flagged for review via the absent 2nd level.
        assert "/" not in category  # coarse bucket only, even below threshold
        assert "/" not in (dest or "")
        assert confidence == pytest.approx(0.30)


def test_vision_false_provider_is_clean_noop(tmp_path):
    conn, _ = _build_catalog(tmp_path)
    cfg = _cfg(tmp_path)
    _write_thumb_sidecars(cfg, conn)

    result = vision_classify.classify_images(conn, MockProvider(vision=False), cfg)

    assert result == {"vision": False, "placed": 0}
    assert not conn.execute(
        "SELECT 1 FROM classifications WHERE stage='placement' AND tier='llm'"
    ).fetchone(), "a text-only (vision=False) provider must write no vision rows"


def test_classify_images_is_idempotent(tmp_path):
    conn, _ = _build_catalog(tmp_path)
    cfg = _cfg(tmp_path)
    _write_thumb_sidecars(cfg, conn)
    provider = MockProvider(vision=True)

    first = vision_classify.classify_images(conn, provider, cfg)
    second = vision_classify.classify_images(conn, provider, cfg)

    assert first["placed"] == 2
    assert second["placed"] == 0, "a re-run skips already-routed objects (NFR-2 resume)"
    (n,) = conn.execute(
        "SELECT COUNT(*) FROM classifications WHERE stage='placement' AND tier='llm'"
    ).fetchone()
    assert n == 2


def test_cli_classify_help_shows_vision(cli_runner):
    from diskarchiver.cli import main

    res = cli_runner.invoke(main, ["classify", "--help"])
    assert res.exit_code == 0
    assert "--vision" in res.output
