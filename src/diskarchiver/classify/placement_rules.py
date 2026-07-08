"""Tier-1 deterministic placement engine — FR-C2, the ≥80%-coverage path.

The direct sibling of :mod:`diskarchiver.disposition.rules`: it is
``rules.py`` with ``stage='placement'`` and a category drawn from
``categories.toml``'s ``tier1_category_map`` (kind → taxonomy destination) plus
the RESEARCH Pitfall-7 path-signal document rules. Its job is to place every
unique object a rule can *confidently* place into the frozen nine-bucket
taxonomy (SPEC §12.1), leaving the ambiguous remainder to the Tier-2 LLM.

Design guarantees, all mirrored from the M1 disposition engine:

  * the nine top-level taxonomy roots are a CLOSED vocabulary — :func:`place`
    refuses any category whose top level is outside :data:`NINE_BUCKETS`, so an
    invented bucket can never reach ``classifications.category`` (T-3-06);
  * :func:`classify_object` is a pure per-object decision over injected catalog
    signals (kind + the set of parent directories a hash was sighted under): no
    OS calls, no source reads (T-3-03 / DD-2 / FR-P5);
  * competing rules are broken by a fixed deterministic precedence (kind rule
    before path-signal rule, path tokens in :data:`_PATH_DOC_TOKENS` order),
    independent of dict/set iteration order;
  * :func:`place_objects_tier1` writes exclusively through the single
    :class:`~diskarchiver.catalog.writer.CatalogWriter` with parameterized
    module-constant SQL (T-3-05 / ASVS V5), DELETE-then-UPSERT so a changed
    verdict replaces — never accretes — a second row (FR-C5 idempotency).

``source`` is ``rule:tier1:<kind>`` for a kind rule and
``rule:tier1:path:<token>`` for a path-signal document rule (§8.6.1 cross-tier
resolution: ``manual > llm > rule``; a rules re-run never overrides a manual or
approved-LLM row — enforced by the tier-scoped DELETE).
"""

from __future__ import annotations

import sqlite3

from diskarchiver import events
from diskarchiver.catalog.writer import CatalogWriter

#: The nine FROZEN top-level taxonomy roots (SPEC §12.1 / config/taxonomy.md).
#: The top level is closed for M2 — only second-level folders may change (D3-12).
NINE_BUCKETS = frozenset(
    {
        "memories",
        "documents",
        "correspondence",
        "projects",
        "library",
        "sensitive",
        "backups",
        "date-uncertain",
        "_meta",
    }
)

#: A ``kind`` whose name starts with this prefix is a document family (docs_office,
#: docs_text_pdf_ebook) — the only kinds a path-signal rule may reroute (Pitfall 7).
_DOC_FAMILY_PREFIX = "docs_"

#: The parent-directory path-signal tokens that route a *document-family* object to
#: ``documents`` (RESEARCH Pitfall 7). Ordered = the deterministic tie-break: the
#: earliest token in this tuple wins when several match an object's sightings.
#: Matched against whole path SEGMENTS (WR-02), so each surface form a real folder
#: uses is enumerated explicitly — both ``invoice`` and its common plural
#: ``invoices`` — rather than relying on a substring match that also fired on
#: unrelated words (``tax`` inside ``taxonomy``).
_PATH_DOC_TOKENS = (
    "finance",
    "tax",
    "invoice",
    "invoices",
    "receipts",
    "medical",
    "legal",
)

#: The bucket a path-signal document rule places into (a nine-bucket top level).
_PATH_DOC_BUCKET = "documents"


def place(category: str) -> str:
    """Return ``category`` after guarding the closed nine-bucket vocabulary.

    A taxonomy node is ``<top-level>[/<second-level>...]``; only the top level is
    frozen (SPEC §12.1 / D3-12). Raises :class:`ValueError` when the top level is
    outside :data:`NINE_BUCKETS` so an invented bucket can never reach
    ``classifications.category`` (T-3-06). Mirrors ``rules.skip``.
    """
    top = category.split("/", 1)[0]
    if top not in NINE_BUCKETS:
        raise ValueError("placement bucket outside the frozen nine: " + repr(category))
    return category


def _kind_destination(kind: str | None, tier1_map: dict) -> str | None:
    """Resolve a ``kind`` to its ``tier1_category_map`` destination, or ``None``.

    Returns ``None`` (the Tier-2 remainder) when the kind is unmapped OR maps to
    ``""`` (TOML's stand-in for the former YAML ``null`` — docs_*, archives|
    disk_images). Composite keys such as ``image_raster+exif_camera`` require a
    richer EXIF signal than a bare recorded ``kind`` carries, so a simple
    ``image_raster`` never matches them (the camera-EXIF reroute is a later,
    signal-bearing path — never a bare-kind guess).
    """
    if not kind:
        return None
    dest = tier1_map.get(kind)
    if dest is None:
        # Multi-kind pattern keys (the only non-composite ones both map to "").
        if kind.startswith(_DOC_FAMILY_PREFIX):
            dest = tier1_map.get("docs_*")
        elif kind in ("archives", "disk_images"):
            dest = tier1_map.get("archives|disk_images")
    return dest or None  # "" ⇒ None (route to Tier-2)


def classify_object(
    kind: str | None,
    parent_dirs: set[str],
    tier1_map: dict,
) -> tuple[str, str] | None:
    """Pure Tier-1 placement decision for one object (no DB / OS / source read).

    ``parent_dirs`` is the set of drive-relative parent directories the object's
    hash was sighted under (supplied by the engine from catalog rows). Returns
    ``(source, category)`` for the winning rule, or ``None`` when no rule
    confidently places the object (it becomes the Tier-2 remainder).

    Precedence (deterministic, independent of iteration order):
      1. the kind rule (``tier1_category_map[kind]``), if it maps to a bucket;
      2. else, for a document family only, a path-signal rule if any parent dir
         contains one of :data:`_PATH_DOC_TOKENS` (earliest token wins).
    """
    candidates: list[tuple[int, str, str]] = []  # (precedence, source, category)

    dest = _kind_destination(kind, tier1_map)
    if dest is not None:
        candidates.append((0, "rule:tier1:" + (kind or ""), place(dest)))

    if kind and kind.startswith(_DOC_FAMILY_PREFIX):
        # Match a path-signal token against whole path SEGMENTS, never as an
        # unbounded substring (WR-02): the old ``token in lowered`` matched
        # ``"tax"`` inside ``taxonomy``/``syntax`` and ``"legal"`` inside
        # ``paralegal``, silently rerouting objects under incidentally-named
        # directories. Splitting each parent path into its components and
        # comparing whole components is boundary-anchored — ``"tax"`` matches a
        # ``tax/`` segment but no longer ``taxonomy/``.
        components = {
            comp
            for parent in parent_dirs
            for comp in parent.lower().replace("\\", "/").split("/")
            if comp
        }
        matched: list[tuple[int, str]] = []
        for index, token in enumerate(_PATH_DOC_TOKENS):
            if token in components:
                matched.append((index, token))
        if matched:
            matched.sort()
            _index, token = matched[0]
            candidates.append((1, "rule:tier1:path:" + token, place(_PATH_DOC_BUCKET)))

    if not candidates:
        return None
    candidates.sort(key=lambda c: (c[0], c[1]))
    _precedence, source, category = candidates[0]
    return source, category


def _resolve_kind(kinds: set[str | None]) -> str | None:
    """Pick ONE non-null kind deterministically from an object's sightings.

    Sightings of one hash normally agree on kind; if they diverge, the
    lexicographically-smallest real kind is chosen so the verdict is stable
    across runs (never dependent on set iteration order).
    """
    real = sorted(k for k in kinds if k)
    return real[0] if real else None


_LIVE_SIGHTINGS_SQL = (
    "SELECT hash, kind, path FROM files "
    "WHERE hash IS NOT NULL AND missing_since_scan_id IS NULL"
)

_PLACEMENT_UPSERT_SQL = (
    "INSERT INTO classifications "
    "(hash, stage, tier, source, category, dest_suggestion, confidence, input_digest, "
    "status, created_at) "
    "VALUES (?, 'placement', 'rule', ?, ?, ?, NULL, NULL, 'proposed', ?) "
    "ON CONFLICT(hash, stage, tier, source) DO UPDATE SET "
    "category=excluded.category, dest_suggestion=excluded.dest_suggestion, "
    "status='proposed', created_at=excluded.created_at"
)

_PLACEMENT_DELETE_SQL = (
    "DELETE FROM classifications WHERE hash=? AND stage='placement' AND tier='rule'"
)


def place_objects_tier1(
    conn: sqlite3.Connection,
    writer: CatalogWriter,
    categories: dict,
) -> int:
    """Write one Tier-1 placement row per confidently-placeable unique object.

    Runs entirely on committed catalog rows (``files.kind`` + ``files.path``): no
    source read, no OS call. Reads every live sighting while the writer queue is
    idle, resolves each object's kind + parent-directory set in pure Python via
    :func:`classify_object`, then submits the mutating writes last through the
    single ``writer`` — a DELETE of every prior ``stage='placement' tier='rule'``
    row for the working set (so a changed verdict, including one that now places
    nothing, cannot accrete a stale row) followed by the UPSERT of the placed
    subset. The writer preserves submission order within a flush, so DELETE lands
    before UPSERT.

    ``categories`` is a loaded rule-pack ``sections`` dict (``config.load_rule_pack
    ('categories').sections``). Returns the number of objects placed.
    """
    tier1_map = categories.get("tier1_category_map", {}) or {}

    kinds_by_hash: dict[bytes, set[str | None]] = {}
    dirs_by_hash: dict[bytes, set[str]] = {}
    for h, kind, path in conn.execute(_LIVE_SIGHTINGS_SQL):
        kinds_by_hash.setdefault(h, set()).add(kind)
        parent, _, _name = path.replace("\\", "/").rpartition("/")
        dirs_by_hash.setdefault(h, set()).add(parent)

    working_hashes = list(kinds_by_hash)
    created_at = events.utc_now()
    placed_rows: list[tuple] = []
    for h in working_hashes:
        kind = _resolve_kind(kinds_by_hash[h])
        result = classify_object(kind, dirs_by_hash[h], tier1_map)
        if result is None:
            continue
        source, category = result
        placed_rows.append((h, source, category, category, created_at))

    # Audit event first (writer still idle → no conn race), then submit the writes.
    events.emit(
        conn,
        "placement-tier1",
        "catalog",
        {"candidates": len(working_hashes), "placed": len(placed_rows)},
    )
    writer.submit(_PLACEMENT_DELETE_SQL, [(h,) for h in working_hashes])
    if placed_rows:
        writer.submit(_PLACEMENT_UPSERT_SQL, placed_rows)
    return len(placed_rows)
