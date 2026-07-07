"""``approve`` verb — Gate-1 skip-manifest approval (§8.6.1, D2-18, FR-C9/FR-R4).

Turns machine-proposed Tier-1 skips into ``approved`` disposition rows — the only
rows ``v_unaccounted`` cites when a drive is retired (FR-V3). Each decision is a
directory-granularity verdict recorded in ``dir_decisions`` (cascading to the
subtree, most-specific-path child-override) PLUS an FR-R4 event, committed
atomically with the ``classifications`` status transition (DD-7, §8.6.1).

Two verdicts live here: the default ``approve-skip`` and ``--defer`` (keep-for-now,
flagged; writes no approved-skip rows). ``reject-keep`` lives in ``reject.py``.

Selector grammar (the single ``cli.py`` positional): ``<slug>`` (with ``--all``) or
``<slug>:<dir>``. Slugs never contain ``:`` (they are hyphen-lowercased, D-03), so
the FIRST colon separates the slug from the drive-relative directory node.
"""

from __future__ import annotations

import sqlite3

import click

from .. import events
from ..disposition import decisions, manifest
from . import open_catalog


def parse_selector(selector: str) -> tuple[str, str | None]:
    """Split ``<slug>[:<dir>]`` → (slug, dir-or-None). Slugs never contain ':'."""
    slug, sep, dir_ = selector.partition(":")
    if not sep:
        return slug, None
    return slug, dir_


def resolve_drive(conn: sqlite3.Connection, slug: str) -> int:
    """Return the drive id for ``slug`` or raise a clean ClickException."""
    row = conn.execute("SELECT id FROM drives WHERE slug=?", (slug,)).fetchone()
    if row is None:
        raise click.ClickException(f"no registered drive with slug '{slug}'.")
    return int(row[0])


def _under_dir_params(dir_: str) -> tuple[str, tuple]:
    """SQL fragment + params selecting files at/under ``dir_`` (component-safe)."""
    if dir_ == "":
        return "", ()
    # 'Backup' matches 'Backup/...'; a sibling 'BackupOld/...' never matches (D2-18).
    return " AND f.path LIKE ?", (dir_ + "/%",)


def reason_for_dir(
    conn: sqlite3.Connection, drive_id: int, dir_: str
) -> tuple[str | None, str | None]:
    """Return (reason, decision_group) for the proposed skips under ``dir_``.

    Reads the Tier-1 proposed skip classifications for files under the node and
    picks ONE reason by the deterministic precedence; the decision group is the
    firing rule id backing that reason. Returns (None, None) when the node has no
    proposed skips (e.g. a sensitive-only directory — approving it is a skip-wise
    no-op, D2-04).
    """
    frag, params = _under_dir_params(dir_)
    rows = conn.execute(
        "SELECT c.category, c.source FROM files f "
        "JOIN classifications c ON c.hash=f.hash AND c.stage='disposition' "
        "AND c.tier='rule' AND c.category LIKE 'skip:%' "
        "WHERE f.drive_id=? AND f.missing_since_scan_id IS NULL" + frag,
        (drive_id, *params),
    ).fetchall()
    return _pick_reason(rows)


def _pick_reason(rows) -> tuple[str | None, str | None]:
    from ..disposition import rules

    reason_to_source: dict[str, str] = {}
    for category, source in rows:
        reason = category.split(":", 1)[1] if ":" in category else category
        reason_to_source.setdefault(reason, source)
    if not reason_to_source:
        return None, None
    reason = rules.reason_precedence(set(reason_to_source))
    return reason, reason_to_source[reason]


def _top_level_groups(
    conn: sqlite3.Connection, drive_id: int
) -> list[tuple[str, str | None, str | None]]:
    """Return (top_dir, reason, decision_group) per top-level proposed-skip group."""
    rows = conn.execute(
        "SELECT f.path, c.category, c.source FROM files f "
        "JOIN classifications c ON c.hash=f.hash AND c.stage='disposition' "
        "AND c.tier='rule' AND c.category LIKE 'skip:%' "
        "WHERE f.drive_id=? AND f.missing_since_scan_id IS NULL",
        (drive_id,),
    ).fetchall()
    by_top: dict[str, list] = {}
    for path, category, source in rows:
        comps = [p for p in path.replace("\\", "/").split("/") if p]
        top = comps[0] if len(comps) > 1 else ""  # first dir component; '' = drive root
        by_top.setdefault(top, []).append((category, source))
    out: list[tuple[str, str | None, str | None]] = []
    for top in sorted(by_top):
        reason, group = _pick_reason(by_top[top])
        out.append((top, reason, group))
    return out


def _decision(
    conn: sqlite3.Connection,
    slug: str,
    drive_id: int,
    dir_: str,
    reason: str | None,
    group: str | None,
    *,
    defer: bool,
) -> tuple[int, int]:
    """Record one verdict + materialize + emit its FR-R4 event, atomically."""
    verdict = "defer" if defer else "approve-skip"
    kind = "disposition-defer" if defer else "disposition-approve"
    decisions.record_decision(conn, drive_id, dir_, verdict, reason, "manual", group)
    objs, byts = decisions.materialize_skips(conn, drive_id)
    events.emit(
        conn,
        kind,
        slug,
        {
            "dir": dir_,
            "verdict": verdict,
            "decision_group": group,
            "reason": reason,
            "objects_skipped": objs,
            "bytes_skipped": byts,
        },
    )
    conn.commit()  # verdict + classifications + event are one atomic transition (DD-7)
    return objs, byts


def run(
    config_path: str | None,
    selector: str,
    *,
    defer: bool = False,
    approve_all: bool = False,
) -> list[str]:
    """Approve (or ``--defer``) a directory node's skip decision, cascading (D2-18)."""
    cfg, conn = open_catalog(config_path)
    try:
        slug, dir_ = parse_selector(selector)
        drive_id = resolve_drive(conn, slug)
        verb = "Deferred" if defer else "Approved"

        if approve_all:
            groups = _top_level_groups(conn, drive_id)
            if not groups:
                raise click.ClickException(
                    f"drive '{slug}' has no proposed skips to {verb.lower()}."
                )
            total_objs = 0
            total_bytes = 0
            for top, reason, group in groups:
                # Each decision group is its own atomic record+materialize+event
                # (per-group commit for resumability, mirroring scan.py).
                objs, byts = _decision(
                    conn, slug, drive_id, top, reason, group, defer=defer
                )
                total_objs, total_bytes = objs, byts
            lines = [
                f"{verb} {len(groups)} top-level skip group(s) on '{slug}': "
                f"{total_objs} objects, {total_bytes} bytes now skip-approved."
            ]
        else:
            if dir_ is None:
                raise click.ClickException(
                    f"approve needs a directory: '<slug>:<dir>' (or use --all). Got '{selector}'."
                )
            reason, group = reason_for_dir(conn, drive_id, dir_)
            objs, byts = _decision(conn, slug, drive_id, dir_, reason, group, defer=defer)
            lines = [
                f"{verb} '{dir_}' on '{slug}': {objs} objects, {byts} bytes now skip-approved."
            ]

        lines.extend(manifest.render(conn, drive_id, slug))
        return lines
    finally:
        conn.close()
