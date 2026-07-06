"""``status`` — the M0 fleet report (FR-R1, D-05).

Renders a plain aligned table of drives with their lifecycle status, count of
hash-verified files, and hashed byte count. ``status <slug>`` narrows to one
drive. The full dashboard / ``--json`` / health banner is Plan 01-07.
"""

from __future__ import annotations

from . import open_catalog

_BASE_QUERY = """
SELECT d.slug,
       d.status,
       COUNT(f.id) FILTER (WHERE f.hash IS NOT NULL) AS hashed_files,
       COALESCE(SUM(CASE WHEN f.hash IS NOT NULL THEN f.size ELSE 0 END), 0) AS hashed_bytes
FROM drives d
LEFT JOIN files f ON f.drive_id = d.id
"""

_HEADERS = ("SLUG", "STATUS", "FILES", "BYTES")


def _render(rows: list[tuple]) -> list[str]:
    if not rows:
        return ["(no drives registered)"]
    table = [_HEADERS] + [(r[0], r[1], str(r[2]), str(r[3])) for r in rows]
    widths = [max(len(row[i]) for row in table) for i in range(len(_HEADERS))]
    return ["  ".join(row[i].ljust(widths[i]) for i in range(len(_HEADERS))) for row in table]


def run(config_path: str | None, slug: str | None) -> list[str]:
    cfg, conn = open_catalog(config_path)
    try:
        if slug:
            rows = conn.execute(
                _BASE_QUERY + " WHERE d.slug=? GROUP BY d.id ORDER BY d.slug", (slug,)
            ).fetchall()
        else:
            rows = conn.execute(_BASE_QUERY + " GROUP BY d.id ORDER BY d.slug").fetchall()
        return _render(rows)
    finally:
        conn.close()
