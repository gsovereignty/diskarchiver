"""``dupes`` verb — cross-drive duplicate-factor + per-drive novelty report (FR-Q2).

Presentation only: every query lives in :mod:`diskarchiver.dedup.reports`; this verb
opens a read-only WAL connection (``db.connect_readonly`` — never blocks the single
writer, T-02-14-01), delegates to the pure report functions, and renders either a
plain aligned terminal table (D2-17 / M0 UX ethos) or a ``--json`` payload.

Four sections (FR-Q2): overall duplicate factor, per-drive duplicate factor, the
largest duplicate groups, and per-drive novelty. The novelty section is surfaced
prominently — objects/bytes unique to a drive are the G2 carousel signal telling the
user which drive to scan next and which are pure copies (safe to retire).
"""

from __future__ import annotations

import json
import sqlite3

from ..catalog import db
from ..dedup import reports
from . import open_catalog


def _table(headers: tuple[str, ...], rows: list[tuple[str, ...]]) -> list[str]:
    """Render a plain aligned table (the ``status._render_fleet`` computed-width idiom)."""
    grid = [headers, *rows]
    widths = [max(len(r[i]) for r in grid) for i in range(len(headers))]
    return ["  ".join(r[i].ljust(widths[i]) for i in range(len(headers))) for r in grid]


def _fmt(value: float) -> str:
    return f"{value:.2f}"


def _render(
    overall: dict, per_drive: list[dict], largest: list[dict], novelty: list[dict]
) -> list[str]:
    lines: list[str] = []

    lines.append(
        f"Overall duplicate factor: {_fmt(overall['count_factor'])}x by count "
        f"({overall['total_sightings']} sightings / {overall['distinct_objects']} objects), "
        f"{_fmt(overall['byte_factor'])}x by bytes "
        f"({overall['total_bytes']} / {overall['unique_bytes']})"
    )

    lines.append("")
    lines.append("Per-drive duplicate factor:")
    lines.extend(
        _table(
            ("DRIVE", "SIGHTINGS", "OBJECTS", "DUP_FACTOR", "BYTES", "DUP_ELSEWHERE"),
            [
                (
                    d["slug"],
                    str(d["sightings"]),
                    str(d["distinct_objects"]),
                    _fmt(d["dup_factor"]),
                    str(d["bytes_total"]),
                    f"{_fmt(d['elsewhere_fraction'] * 100)}%",
                )
                for d in per_drive
            ],
        )
    )

    lines.append("")
    lines.append("Largest duplicate groups:")
    if largest:
        lines.extend(
            _table(
                ("HASH", "SIZE", "COPIES", "SIGHTINGS", "WASTED_BYTES"),
                [
                    (
                        g["hash"][:16],
                        str(g["size"]),
                        str(g["copies"]),
                        str(g["sighting_count"]),
                        str(g["wasted_bytes"]),
                    )
                    for g in largest
                ],
            )
        )
    else:
        lines.append("  (no cross-drive duplicates)")

    lines.append("")
    lines.append("Per-drive novelty (scan-next signal; a pure copy is safe to retire):")
    lines.extend(
        _table(
            ("DRIVE", "OBJECTS", "NOVEL_OBJECTS", "NOVEL_BYTES", "NOTE"),
            [
                (
                    n["slug"],
                    str(n["objects_total"]),
                    str(n["novel_objects"]),
                    str(n["novel_bytes"]),
                    "pure copy" if n["pure_copy"] else "",
                )
                for n in novelty
            ],
        )
    )
    return lines


def run(config_path: str | None, json_output: bool = False) -> list[str]:
    """Report duplicate factor + largest groups + per-drive novelty (FR-Q2)."""
    # Ensure the catalog exists / is migrated (RW), then read through a read-only WAL
    # connection so the report can never mutate the catalog or block the writer.
    cfg, rw = open_catalog(config_path)
    rw.close()
    conn: sqlite3.Connection = db.connect_readonly(cfg.catalog_path)
    try:
        overall = reports.overall_duplicate_factor(conn)
        per_drive = reports.per_drive_duplicate_factor(conn)
        largest = reports.largest_duplicate_groups(conn)
        novelty = reports.drive_novelty(conn)
    finally:
        conn.close()

    if json_output:
        return [
            json.dumps(
                {
                    "overall": overall,
                    "per_drive": per_drive,
                    "largest_groups": largest,
                    "novelty": novelty,
                }
            )
        ]
    return _render(overall, per_drive, largest, novelty)
