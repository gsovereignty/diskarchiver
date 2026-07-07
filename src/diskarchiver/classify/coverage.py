"""Tier-1 coverage harness (FR-C2 ≥80%) + D3-12 taxonomy-vs-real-data fit report.

Read-only measurement over the catalog, in the ``dedup/reports.py`` convention:
every function takes an ALREADY-OPEN :class:`sqlite3.Connection` and issues only
``SELECT`` statements — no writes, no source reads, no OS calls. It measures the
output of :mod:`diskarchiver.classify.placement_rules` (the Tier-1 engine); it
does NOT run the engine itself (the command layer runs placement first, then
calls this to report).

Two views on the same placement rows:

  * :func:`tier1_coverage` — the FR-C2 ≥80% bar. Denominator = the *unique keep
    objects* (a ``stage='disposition'`` ``keep`` verdict with no ``skip:*`` row);
    numerator = those also carrying a ``stage='placement' tier='rule'`` row. The
    per-bucket volume breakdown (over every placement row) is the raw taxonomy
    signal.
  * :func:`taxonomy_fit_report` — the D3-12 sanity-check. For each top-level
    bucket it reports object/byte volume and a sample of "poorly-fitting" objects
    — placements sitting at a *top-level bucket* with no enumerated second-level
    folder (D3-13: those route to review, never a silently-invented folder). The
    enumerated second-level folders are PARSED from ``config/taxonomy.md`` (the
    same shipped file the Tier-2 prompt renders byte-identically) — never
    hard-coded in Python — so the report tracks the user-governed taxonomy.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from diskarchiver.classify.placement_rules import NINE_BUCKETS

#: The shipped FR-C1 taxonomy, anchored at the repo root (mirrors
#: ``llm/prompt.py``'s ``_TAXONOMY_PATH`` so both read the one governed file).
_DEFAULT_TAXONOMY_PATH = Path(__file__).resolve().parents[3] / "config" / "taxonomy.md"

#: How many poorly-fitting placements the fit report samples (bounded output).
_DEFAULT_SAMPLE_LIMIT = 50


def _hexit(value: object) -> object:
    """Hex-encode a BLOB hash for JSON-safe, human-readable output (reports.py idiom)."""
    if isinstance(value, (bytes, bytearray)):
        return value.hex()
    return value


# ── FR-C2: Tier-1 coverage of unique keep objects ─────────────────────────────

# A "keep object" = a distinct hash with a disposition keep verdict and NO skip:*
# row (skips need no placement, so they are outside the coverage denominator).
_TOTAL_KEEP_SQL = """
SELECT COUNT(*) FROM (
  SELECT c.hash FROM classifications c
  WHERE c.stage='disposition' AND c.category='keep'
    AND NOT EXISTS (
      SELECT 1 FROM classifications s
      WHERE s.hash=c.hash AND s.stage='disposition' AND s.category LIKE 'skip:%'
    )
  GROUP BY c.hash
)
"""

# Keep objects that ALSO carry a Tier-1 placement row — the coverage numerator.
_PLACED_KEEP_SQL = """
SELECT COUNT(*) FROM (
  SELECT c.hash FROM classifications c
  WHERE c.stage='disposition' AND c.category='keep'
    AND NOT EXISTS (
      SELECT 1 FROM classifications s
      WHERE s.hash=c.hash AND s.stage='disposition' AND s.category LIKE 'skip:%'
    )
    AND EXISTS (
      SELECT 1 FROM classifications p
      WHERE p.hash=c.hash AND p.stage='placement' AND p.tier='rule'
    )
  GROUP BY c.hash
)
"""

# Every Tier-1 placement row joined to its object size (for the per-bucket volume).
_PLACEMENT_VOLUME_SQL = """
SELECT c.hash, c.category, o.size
FROM classifications c
JOIN objects o ON o.hash = c.hash
WHERE c.stage='placement' AND c.tier='rule'
ORDER BY c.category, c.hash
"""


def _bucket_and_second(category: str) -> tuple[str, str | None]:
    """Split a taxonomy node into ``(top-level bucket, second-level or None)``."""
    top, sep, rest = category.partition("/")
    if not sep:
        return top, None
    return top, rest.split("/", 1)[0]


def _per_bucket_volume(conn: sqlite3.Connection) -> list[dict]:
    """Object/byte volume per top-level bucket over every Tier-1 placement row."""
    agg: dict[str, dict[str, int]] = {}
    for _hash, category, size in conn.execute(_PLACEMENT_VOLUME_SQL):
        bucket, _second = _bucket_and_second(category)
        entry = agg.setdefault(bucket, {"objects": 0, "bytes": 0})
        entry["objects"] += 1
        entry["bytes"] += int(size or 0)
    return [
        {"bucket": bucket, "objects": entry["objects"], "bytes": entry["bytes"]}
        for bucket, entry in sorted(agg.items())
    ]


def tier1_coverage(conn: sqlite3.Connection) -> dict:
    """Tier-1 placement coverage of the unique keep objects (FR-C2 ≥80% bar).

    ``coverage_pct`` is ``placed / total_keep * 100`` (``0.0`` on an empty keep
    set — never a ``ZeroDivisionError``); ``meets_target`` is the ≥80% M2 gate.
    ``per_bucket`` is the object/byte volume per top-level bucket (the taxonomy
    sanity signal). Read-only.
    """
    (total_keep,) = conn.execute(_TOTAL_KEEP_SQL).fetchone()
    (placed,) = conn.execute(_PLACED_KEEP_SQL).fetchone()
    total_keep = int(total_keep)
    placed = int(placed)
    coverage_pct = (placed / total_keep * 100.0) if total_keep else 0.0
    return {
        "total_keep": total_keep,
        "placed": placed,
        "remainder": total_keep - placed,
        "coverage_pct": coverage_pct,
        "meets_target": coverage_pct >= 80.0,
        "per_bucket": _per_bucket_volume(conn),
    }


# ── D3-12: taxonomy-vs-real-data fit report ───────────────────────────────────


def _extract_fenced_block(text: str) -> list[str]:
    """Return the lines inside the FIRST ``` fenced block of ``text``."""
    block: list[str] = []
    in_block = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            if in_block:
                break
            in_block = True
            continue
        if in_block:
            block.append(line)
    return block


def second_level_folders(taxonomy_path: str | Path | None = None) -> dict[str, set[str]]:
    """Parse the enumerated second-level folders per bucket from ``taxonomy.md``.

    Reads the shipped ``config/taxonomy.md`` (the byte-identical Tier-2 prompt
    source) and extracts, from its fenced tree, the second-level folder names each
    frozen top-level bucket enumerates — in BOTH forms the file uses: a brace list
    (``documents/{finance,legal,...}/``) and indented children (``memories/`` then
    ``photos/…``). Variable placeholders (``<person-or-account>``, ``<YYYY_name>``)
    are NOT folders and are excluded, so those buckets enumerate an empty set (any
    placement there is inherently a review item). Never hard-coded in Python
    (D3-12: the taxonomy is user-governed).
    """
    path = Path(taxonomy_path) if taxonomy_path is not None else _DEFAULT_TAXONOMY_PATH
    text = path.read_text(encoding="utf-8")

    folders: dict[str, set[str]] = {bucket: set() for bucket in NINE_BUCKETS}
    current: str | None = None
    for raw in _extract_fenced_block(text):
        content = raw.split("#", 1)[0].rstrip()  # drop trailing inline comments
        token = content.strip()
        if not token:
            continue
        indent = len(content) - len(content.lstrip(" "))
        head = token.split("/", 1)[0].split("{", 1)[0].strip()

        if indent <= 2 and head in NINE_BUCKETS:
            current = head
            if "{" in token and "}" in token:
                inner = token[token.index("{") + 1 : token.index("}")]
                for name in inner.split(","):
                    name = name.strip()
                    if name and not name.startswith("<"):
                        folders[current].add(name)
        elif indent == 4 and current is not None:
            child = token.split("/", 1)[0].split("{", 1)[0].strip()
            if child and not child.startswith("<"):
                folders[current].add(child)
        # indent >= 6 (e.g. backups/time-machine/latest/…) is a third level: skip.
    return folders


def taxonomy_fit_report(
    conn: sqlite3.Connection,
    *,
    taxonomy_path: str | Path | None = None,
    sample_limit: int = _DEFAULT_SAMPLE_LIMIT,
) -> dict:
    """D3-12 taxonomy-fit report: per-bucket volume + a needs-review sample.

    A placement is "poorly-fitting" when it sits at a top-level bucket with no
    enumerated second-level folder assigned (or a second level absent from the
    taxonomy) — those route to review (D3-13). The report NEVER invents a folder
    name: every sample entry echoes the category the engine actually wrote and
    flags it, it never proposes a second level. Read-only.
    """
    enumerated = second_level_folders(taxonomy_path)
    per_bucket: dict[str, dict[str, int]] = {}
    needs_review_sample: list[dict] = []
    poorly_fitting = 0

    for hash_, category, size in conn.execute(_PLACEMENT_VOLUME_SQL):
        bucket, second = _bucket_and_second(category)
        entry = per_bucket.setdefault(bucket, {"objects": 0, "bytes": 0, "needs_review": 0})
        entry["objects"] += 1
        entry["bytes"] += int(size or 0)

        fits = second is not None and second in enumerated.get(bucket, set())
        if not fits:
            poorly_fitting += 1
            entry["needs_review"] += 1
            if len(needs_review_sample) < sample_limit:
                reason = (
                    "no second-level folder assigned (D3-13 → review)"
                    if second is None
                    else "second level not in the enumerated taxonomy (D3-13 → review)"
                )
                needs_review_sample.append(
                    {
                        "hash": _hexit(hash_),
                        "bucket": bucket,
                        "category": category,
                        "second_level": second,
                        "reason": reason,
                    }
                )

    buckets = []
    for bucket in sorted(set(per_bucket) | set(enumerated)):
        agg = per_bucket.get(bucket, {"objects": 0, "bytes": 0, "needs_review": 0})
        buckets.append(
            {
                "bucket": bucket,
                "objects": agg["objects"],
                "bytes": agg["bytes"],
                "needs_review": agg["needs_review"],
                "enumerated_second_level": sorted(enumerated.get(bucket, set())),
            }
        )

    return {
        "buckets": buckets,
        "poorly_fitting": poorly_fitting,
        "needs_review_sample": needs_review_sample,
    }
