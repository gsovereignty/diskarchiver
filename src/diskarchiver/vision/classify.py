"""FR-C6 coarse vision routing of EXIF-less images (03-08 Task 3, vision slice).

:func:`classify_images` runs a vision-capable local model over cheap thumbnails
through the SAME NFR-11 ``llm`` :class:`~diskarchiver.llm.protocol.Provider` and
write path as text Tier-2 placement — no second provider abstraction, no
``if model==`` branch. It is gated by the ``vision`` capability probe: when the
configured provider is NOT vision-capable it is a CLEAN no-op returning zero
(never an error), so a text-only / de-scoped config simply skips the whole slice
(the D3-08 separability guarantee).

Design constraints honoured:

  * **Coarse routing only (RESEARCH FR-C6).** A small VLM is unreliable on fine
    labels (~18–25% error), so a validated vision verdict is recorded at the
    TOP-LEVEL bucket only — never a 2nd-level folder. Every vision placement is
    therefore a needs_review row (D3-13, surfaced by the taxonomy-fit report);
    a below-threshold verdict is likewise written coarse + flagged, never dropped
    and never a silent fine label.
  * **The model sees only the thumbnail (FR-S10), not the source or full image.**
    The thumbnail sidecar bytes are read UPSTREAM here (a destination sidecar,
    not the CAS source) and attached to the item, keeping ``llm/`` free of any
    file read (mirrors the 03-05 excerpt attachment).
  * **D3-04 forced overrides filtered upstream.** Sensitive objects and Time
    Machine members never enter the candidate set (defence-in-depth SQL).
  * **Audit + idempotency (FR-C5).** ``input_digest`` = BLAKE3 of exactly the
    rendered prompt PLUS the thumbnail bytes; the ``ON CONFLICT`` upsert +
    per-object resume skip make a re-run reproduce identical rows without
    rewriting committed ones (NFR-2). A distinct ``source`` (the vision model tag)
    keeps vision rows auditably separate from text placement rows.
"""

from __future__ import annotations

import sqlite3

import blake3

from diskarchiver import events
from diskarchiver.classify import placement_rules, provenance
from diskarchiver.classify.tier2 import _PLACEMENT_LLM_UPSERT_SQL
from diskarchiver.llm import batch
from diskarchiver.llm import prompt as prompt_mod
from diskarchiver.llm.retry import SUPERSEDE_ON_PROMPT_CHANGE_SQL, run_batch, tier2_source
from diskarchiver.vision import thumbnails

#: Placeholder vision-model tag until the human-verified real tag is set in
#: ``[vision].model`` (the package-legitimacy checkpoint, deferred). NEVER
#: presented as a verified name — a bracketed [ASSUMED] marker, like the 03-06
#: text adapters' placeholder.
_ASSUMED_VISION_MODEL = "[ASSUMED-vision]"

#: Below this the vision verdict is too weak to trust even coarsely, but it is
#: still recorded (coarse + needs_review) rather than dropped — pilot-tunable
#: (D3-11), a conservative starting point only.
DEFAULT_VISION_MIN_CONFIDENCE = 0.60

# EXIF-less image objects in the placement remainder that carry a thumbnail:
# unique keep objects (no skip:*) that are NOT sensitive, NOT Time-Machine-only,
# have no Tier-1 rule placement, have ``objects.thumb=1``, and have at least one
# live image sighting with NO camera EXIF (the population Tier-1/text-Tier-2
# cannot place — scans, screenshots, EXIF-stripped rasters). Mirrors
# ``batch._REMAINDER_SQL`` (the D3-04 upstream filter) + the image/EXIF predicate.
_VISION_CANDIDATES_SQL = """
SELECT DISTINCT c.hash
FROM classifications c
JOIN objects o ON o.hash=c.hash
WHERE c.stage='disposition' AND c.category='keep'
  AND o.sensitive=0 AND o.thumb=1
  AND NOT EXISTS (SELECT 1 FROM classifications s
                  WHERE s.hash=c.hash AND s.stage='disposition' AND s.category LIKE 'skip:%')
  AND NOT EXISTS (SELECT 1 FROM classifications p
                  WHERE p.hash=c.hash AND p.stage='placement' AND p.tier='rule')
  AND EXISTS (
        SELECT 1 FROM files f
        WHERE f.hash=c.hash AND f.missing_since_scan_id IS NULL
          AND f.kind LIKE 'image%' AND f.exif IS NULL
          AND (f.tree_instance_id IS NULL OR f.tree_instance_id NOT IN (
                 SELECT id FROM tree_instances WHERE kind='backup:time-machine'))
      )
ORDER BY c.hash
"""

_OBJECT_SIZE_SQL = "SELECT size FROM objects WHERE hash=?"


def _vision_model(cfg) -> str:
    """The vision model tag from ``[vision].model``, or the [ASSUMED] placeholder."""
    return (getattr(cfg, "vision", None) or {}).get("model") or _ASSUMED_VISION_MODEL


def select_vision_candidates(conn: sqlite3.Connection) -> list[dict]:
    """Return the EXIF-less-image vision candidate set (D3-04-filtered), by hash.

    Each item is ``{id (hex), hash (bytes), stage='placement', directories
    (FR-Q4 ranked), size}`` — the thumbnail bytes are attached later (upstream of
    the provider), so this stays a pure read-only catalog query.
    """
    items: list[dict] = []
    for (h,) in conn.execute(_VISION_CANDIDATES_SQL).fetchall():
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


def _read_thumbnail(staging_root: str | None, digest: bytes) -> bytes:
    """Read the destination thumbnail sidecar bytes (best-effort, never a source).

    Returns ``b""`` when no destination is configured or the sidecar is absent —
    the model then simply has no image for that item (it is left unrouted rather
    than fabricated).
    """
    if staging_root is None:
        return b""
    sidecar = thumbnails.thumb_sidecar_path(staging_root, digest)
    try:
        with open(sidecar, "rb") as fh:  # read-mode: a destination sidecar, not a source
            return fh.read()
    except OSError:
        return b""


def _input_digest(item: dict, thumbnail: bytes, exemplars) -> str:
    """BLAKE3 of exactly what the model saw: the rendered prompt + thumbnail bytes."""
    rendered = prompt_mod.render_prompt("placement", item, list(exemplars))
    return blake3.blake3(rendered.full.encode("utf-8") + thumbnail).hexdigest()


def _coarse_row(result: dict) -> tuple[str, float | None, str | None] | None:
    """Map a vision ladder result to a COARSE ``(bucket, confidence, rationale)``.

    Returns ``None`` for a malformed / never-validated result (the object stays in
    the reviewable remainder — never dropped, never mis-placed). A validated
    verdict is reduced to its TOP-LEVEL bucket only (coarse routing, no fine
    label): the closed nine-bucket guard rejects an invented bucket (T-3-06).
    """
    if result.get("status") == "needs_review" or result.get("verdict") is None:
        return None
    verdict = result["verdict"]
    top = placement_rules.place(verdict["category"]).split("/", 1)[0]  # coarse only
    return top, verdict.get("confidence"), verdict.get("rationale")


def _completed_hashes(conn: sqlite3.Connection, source: str) -> set[bytes]:
    """Hashes already carrying a current-``source`` vision placement row (resume set)."""
    return {
        row[0]
        for row in conn.execute(
            "SELECT hash FROM classifications "
            "WHERE stage='placement' AND tier='llm' AND source=?",
            (source,),
        ).fetchall()
    }


def classify_images(conn: sqlite3.Connection, provider, cfg, *, exemplars=()) -> dict:
    """Coarsely route EXIF-less images via the vision model (FR-C6). See module doc.

    Returns ``{"vision": bool, "placed": int}``. A non-vision provider yields
    ``{"vision": False, "placed": 0}`` with zero side effects (clean no-op — the
    separability guarantee). Idempotent + resumable: committed rows survive
    interruption and are skipped on re-run; unchanged inputs reproduce identically.
    """
    caps = provider.probe()
    if not caps.vision:
        return {"vision": False, "placed": 0}  # clean no-op — text-only / de-scoped

    model = _vision_model(cfg)
    place_pv = prompt_mod.prompt_version(
        "placement", prompt_mod.render_prompt("placement", {}, list(exemplars)).system
    )
    source = tier2_source(model, place_pv)

    staging_root = thumbnails._staging_root(cfg)
    items = select_vision_candidates(conn)
    done = _completed_hashes(conn, source)
    items = [i for i in items if i["hash"] not in done]  # resume: skip completed
    if not items:
        return {"vision": True, "placed": 0}

    for item in items:
        thumbnail = _read_thumbnail(staging_root, item["hash"])
        item["thumbnail"] = thumbnail  # model input = the thumbnail (FR-S10), not source
        # Thread the mined FR-C7 exemplars onto the item the adapter reads (WR-03),
        # so the rendered prompt matches the exemplar list folded into
        # ``input_digest`` (FR-C5). NOTE: image transport itself (WR-04) is a
        # separate, out-of-scope defect — this only keeps digest/render consistent.
        item["exemplars"] = list(exemplars)
        item["input_digest"] = _input_digest(item, thumbnail, exemplars)

    written = 0
    for group in batch.pack_batches(items, caps, "placement"):
        members = group["items"]
        ladder = run_batch(members, provider, place_pv)
        created_at = events.utc_now()
        rows: list[tuple] = []
        for item, result in zip(members, ladder, strict=True):
            mapped = _coarse_row(result)
            if mapped is None:
                continue  # unrouted → stays in the reviewable remainder (never dropped)
            bucket, confidence, rationale = mapped
            # Coarse: category AND dest_suggestion are the top-level bucket only —
            # no 2nd-level folder ⇒ a needs_review row for a human to assign it.
            rows.append(
                (item["hash"], source, bucket, bucket, confidence,
                 rationale, item["input_digest"], created_at)
            )
        for row in rows:
            conn.execute(SUPERSEDE_ON_PROMPT_CHANGE_SQL, (row[0], "placement", source))
        if rows:
            conn.executemany(_PLACEMENT_LLM_UPSERT_SQL, rows)
        events.emit(
            conn,
            "classify-vision-batch",
            "placement",
            {"batch": group["resume_key"], "rows": len(rows)},
        )
        conn.commit()
        written += len(rows)
    return {"vision": True, "placed": written}
