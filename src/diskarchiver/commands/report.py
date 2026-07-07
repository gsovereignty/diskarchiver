"""``report`` verb — object location sets (FR-Q1) + backup-drift views (FR-Q3).

Presentation only: all SQL lives in :mod:`diskarchiver.dedup.reports`; this verb opens
a read-only WAL connection (``db.connect_readonly`` — never blocks the single writer,
T-02-14-01), dispatches on a fixed ``kind`` allow-list, and renders a plain aligned
terminal table (D2-17) or a ``--json`` payload.

Kinds (validated against ``_KINDS`` — an unknown kind raises a clean
``click.ClickException``, never a traceback, T-02-14-04):

* ``objects`` / ``locations`` → FR-Q1 unique objects and their full location sets
  (drive, path, mtime, birthtime per sighting).
* ``same-content`` → FR-Q3 objects sighted under ≥2 distinct basenames.
* ``same-name``    → FR-Q3 basenames mapped to ≥2 distinct content hashes.

NOTE (cli wiring): the ``cli.py`` ``report`` delegator registered by 02-02 currently
passes only ``(config, json_output)`` and no ``kind``. Supplying ``kind`` from the CLI
is a follow-up owned by whoever owns ``cli.py`` (02-02) — this plan does NOT modify
``cli.py`` (see 02-14 PLAN action). The ``run()`` surface here is the FR-Q1/Q3 contract
the 02-14 tests exercise directly.
"""

from __future__ import annotations

import json
import sqlite3

import click

from ..catalog import db
from ..dedup import reports
from . import open_catalog

#: The fixed report-kind allow-list (T-02-14-04 injection guard).
_KINDS = ("objects", "locations", "same-content", "same-name")


def _table(headers: tuple[str, ...], rows: list[tuple[str, ...]]) -> list[str]:
    """Render a plain aligned table (the ``status._render_fleet`` computed-width idiom)."""
    if not rows:
        return ["  (none)"]
    grid = [headers, *rows]
    widths = [max(len(r[i]) for r in grid) for i in range(len(headers))]
    return ["  ".join(r[i].ljust(widths[i]) for i in range(len(headers))) for r in grid]


def _render(kind: str, rows: list[dict]) -> list[str]:
    if kind in ("objects", "locations"):
        return [f"Object location sets ({len(rows)} sightings):"] + _table(
            ("HASH", "DRIVE_ID", "SIZE", "MTIME", "PATH"),
            [
                (r["hash"][:16], str(r["drive_id"]), str(r["size"]), r["mtime"] or "-", r["path"])
                for r in rows
            ],
        )
    if kind == "same-content":
        return ["Same content, different name (FR-Q3):"] + _table(
            ("HASH", "NAMES", "SIGHTINGS", "BASENAMES"),
            [
                (
                    r["hash"][:16],
                    str(r["name_count"]),
                    str(r["sighting_count"]),
                    ", ".join(r["names"]),
                )
                for r in rows
            ],
        )
    # same-name
    return ["Same name, different content (FR-Q3):"] + _table(
        ("BASENAME", "DISTINCT_HASHES", "SIGHTINGS"),
        [(r["basename"], str(r["hash_count"]), str(r["sighting_count"])) for r in rows],
    )


def run(config_path: str | None, kind: str, json_output: bool = False) -> list[str]:
    """Render an FR-Q1 location-set or FR-Q3 drift report for ``kind``."""
    if kind not in _KINDS:
        raise click.ClickException(
            f"unknown report '{kind}'; choose {'|'.join(_KINDS)}"
        )

    # Ensure the catalog exists / is migrated (RW), then read through a read-only WAL
    # connection so the report can never mutate the catalog or block the writer.
    cfg, rw = open_catalog(config_path)
    rw.close()
    conn: sqlite3.Connection = db.connect_readonly(cfg.catalog_path)
    try:
        if kind in ("objects", "locations"):
            rows = reports.object_locations(conn)
        elif kind == "same-content":
            rows = reports.same_content_diff_name(conn)
        else:  # same-name
            rows = reports.same_name_diff_content(conn)
    finally:
        conn.close()

    if json_output:
        return [json.dumps({"kind": kind, "rows": rows})]
    return _render(kind, rows)
