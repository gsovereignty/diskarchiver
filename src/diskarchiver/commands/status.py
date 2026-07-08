"""``status`` — the M0 fleet + per-drive report (FR-R1, D-05/D-07/D-08).

Two views (D-07):

* **fleet** (no argument) — every drive with its device slug, lifecycle status, an
  always-shown health-flag column (D-08), the byte counts (``SCANNED`` today;
  ``STAGED``/``APPLIED``/``VERIFIED`` columns are present but ``0`` until those M1+
  stages exist), and a read-error count.
* **per-drive** (``status <slug>``) — that one drive's counts, health, the latest
  ``scans`` generation summary (files_seen / bytes_hashed / errors / status), and
  its most recent audit ``events``.

Rendering is a plain aligned table by default (D-05 — no ``rich``/TUI) or a valid
machine-readable object under ``--json``. A prominent top banner is printed
whenever any drive is ``suspect``/``failing`` or carries an *unwaived* read-error
manifest (D-08). All reads go through a read-only WAL connection so ``status``
can never mutate the catalog and never blocks the single writer (T-07-03).
"""

from __future__ import annotations

import json
import sqlite3

from ..catalog import db
from . import open_catalog

#: Distinctive banner marker (grep-able) printed above the fleet table when any
#: drive needs attention (D-08).
BANNER_MARKER = "!! HEALTH ALERT"

_FLEET_QUERY = """
SELECT d.id AS drive_id,
       d.slug AS slug,
       d.status AS status,
       dev.health AS health,
       COUNT(f.id) FILTER (WHERE f.hash IS NOT NULL) AS files,
       COALESCE(SUM(CASE WHEN f.hash IS NOT NULL THEN f.size ELSE 0 END), 0) AS scanned_bytes,
       COUNT(f.id) FILTER (WHERE f.error IS NOT NULL) AS errors,
       COUNT(f.id) FILTER (WHERE f.excluded_reason IS NOT NULL) AS excluded
FROM drives d
JOIN devices dev ON dev.id = d.device_id
LEFT JOIN files f ON f.drive_id = d.id
GROUP BY d.id
ORDER BY d.slug
"""

_HEADERS = (
    "SLUG",
    "STATUS",
    "HEALTH",
    "FILES",
    "SCANNED",
    "STAGED",
    "APPLIED",
    "VERIFIED",
    "ERRORS",
)


def _fleet(conn: sqlite3.Connection) -> list[dict]:
    """Return one dict per drive with cheap aggregate counts (fleet dashboard)."""
    drives = []
    for row in conn.execute(_FLEET_QUERY):
        drive_id, slug, status, health, files, scanned, errors, excluded = row
        drives.append(
            {
                "_drive_id": drive_id,
                "slug": slug,
                "status": status,
                "health": health,
                "files": files,
                "scanned_bytes": scanned,
                # M1+ stages: columns present, always 0 in M0 (R-OQ2).
                "staged_bytes": 0,
                "applied_bytes": 0,
                "verified_bytes": 0,
                "errors": errors,
                # Explicit, reason-tagged path exclusions (G1): enumerated +
                # recorded but never hashed. Surfaced per-drive (R4).
                "excluded": excluded,
            }
        )
    return drives


def _waived(conn: sqlite3.Connection, slug: str) -> bool:
    """True if the latest attach session for ``slug`` carries a health waiver (D-10)."""
    row = conn.execute(
        "SELECT detail FROM events WHERE kind='attach' AND subject=? ORDER BY id DESC LIMIT 1",
        (slug,),
    ).fetchone()
    if row is None or row[0] is None:
        return False
    try:
        return bool(json.loads(row[0]).get("accept_risk"))
    except (TypeError, ValueError):
        return False


def _attention(conn: sqlite3.Connection, drive: dict) -> bool:
    """True if a drive is suspect/failing or has an unwaived read-error manifest (D-08)."""
    if drive["health"] in ("suspect", "failing"):
        return True
    return drive["errors"] > 0 and not _waived(conn, drive["slug"])


def _last_scan(conn: sqlite3.Connection, drive_id: int) -> dict | None:
    """The latest ``scans`` generation summary for a drive (D-07), or None."""
    row = conn.execute(
        "SELECT id, started_at, finished_at, status, files_seen, bytes_hashed, errors "
        "FROM scans WHERE drive_id=? ORDER BY id DESC LIMIT 1",
        (drive_id,),
    ).fetchone()
    if row is None:
        return None
    keys = ("id", "started_at", "finished_at", "status", "files_seen", "bytes_hashed", "errors")
    return dict(zip(keys, row, strict=True))


def _recent_events(conn: sqlite3.Connection, slug: str, limit: int = 10) -> list[dict]:
    """The most recent audit events for a drive (D-07)."""
    rows = conn.execute(
        "SELECT at, kind, detail FROM events WHERE subject=? ORDER BY id DESC LIMIT ?",
        (slug, limit),
    ).fetchall()
    out = []
    for at, kind, detail in rows:
        try:
            parsed = json.loads(detail) if detail is not None else None
        except (TypeError, ValueError):
            parsed = detail
        out.append({"at": at, "kind": kind, "detail": parsed})
    return out


def _drive_view(conn: sqlite3.Connection, drive: dict) -> dict:
    """Assemble the per-drive object: counts + health + last-scan + recent events."""
    view = {k: v for k, v in drive.items() if k != "_drive_id"}
    view["attention"] = _attention(conn, drive)
    view["last_scan"] = _last_scan(conn, drive["_drive_id"])
    view["recent_events"] = _recent_events(conn, drive["slug"])
    return view


def _render_fleet(drives: list[dict]) -> list[str]:
    if not drives:
        return ["(no drives registered)"]

    def _cells(d: dict) -> tuple[str, ...]:
        return (
            d["slug"],
            d["status"],
            d["health"],
            str(d["files"]),
            str(d["scanned_bytes"]),
            str(d["staged_bytes"]),
            str(d["applied_bytes"]),
            str(d["verified_bytes"]),
            str(d["errors"]),
        )

    table = [_HEADERS] + [_cells(d) for d in drives]
    widths = [max(len(row[i]) for row in table) for i in range(len(_HEADERS))]
    return ["  ".join(row[i].ljust(widths[i]) for i in range(len(_HEADERS))) for row in table]


def _render_drive(view: dict) -> list[str]:
    lines = [
        f"Drive:   {view['slug']}",
        f"Status:  {view['status']}",
        f"Health:  {view['health']}",
        f"Files:   {view['files']} hashed, {view['errors']} read-error(s)",
        f"Excluded: {view['excluded']}",
        f"Scanned: {view['scanned_bytes']} bytes "
        f"(staged {view['staged_bytes']}, applied {view['applied_bytes']}, "
        f"verified {view['verified_bytes']})",
    ]
    ls = view["last_scan"]
    if ls is None:
        lines.append("Last scan: (never scanned)")
    else:
        lines.append(
            f"Last scan #{ls['id']} [{ls['status']}]: {ls['files_seen']} files seen, "
            f"{ls['bytes_hashed']} bytes hashed, {ls['errors']} errors "
            f"(started {ls['started_at']}, finished {ls['finished_at'] or '-'})"
        )
    lines.append("Recent events:")
    if not view["recent_events"]:
        lines.append("  (none)")
    else:
        for ev in view["recent_events"]:
            lines.append(f"  {ev['at']}  {ev['kind']}")
    return lines


def run(config_path: str | None, slug: str | None, json_output: bool = False) -> list[str]:
    # Ensure the catalog exists / is migrated (RW), then read through a read-only
    # WAL connection so status can never mutate the catalog or block the writer.
    cfg, rw = open_catalog(config_path)
    rw.close()
    conn = db.connect_readonly(cfg.catalog_path)
    try:
        drives = _fleet(conn)

        if slug:
            drive = next((d for d in drives if d["slug"] == slug), None)
            if drive is None:
                import click

                raise click.ClickException(f"no registered drive with slug '{slug}'.")
            view = _drive_view(conn, drive)
            if json_output:
                return [json.dumps(view)]
            return _render_drive(view)

        needs_banner = [d for d in drives if _attention(conn, d)]
        if json_output:
            payload = {
                "drives": [{k: v for k, v in d.items() if k != "_drive_id"} for d in drives],
                "attention": bool(needs_banner),
            }
            return [json.dumps(payload)]

        lines: list[str] = []
        if needs_banner:
            slugs = ", ".join(d["slug"] for d in needs_banner)
            lines.append(
                f"{BANNER_MARKER}: {len(needs_banner)} drive(s) need attention "
                f"(suspect/failing or unwaived read errors): {slugs}"
            )
        lines.extend(_render_fleet(drives))
        return lines
    finally:
        conn.close()
