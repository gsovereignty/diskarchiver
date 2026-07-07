"""``reject`` verb — Gate-1 skip-manifest rejection (§8.6.1, D2-18, FR-C9/FR-R4).

Records a ``reject-keep`` verdict at a directory node: the subtree is RETAINED. As
a more-specific (longer-prefix) verdict it overrides an enclosing parent's
``approve-skip`` cascade (child-override, D2-18) — so ``reject <slug>:<parent>/<child>``
after ``approve <slug>:<parent>`` keeps the child subtree while the rest of the
parent stays skipped. Rematerialization supersedes any approved-skip classification
rows for objects now kept under the subtree (§8.6.1 cross-tier: newest verdict
wins). The verdict + its FR-R4 event commit atomically with the transition (DD-7).

Selector grammar matches ``approve``: ``<slug>:<dir>`` (a directory is required).
"""

from __future__ import annotations

import click

from .. import events
from ..disposition import decisions, manifest
from . import open_catalog
from .approve import parse_selector, resolve_drive


def run(config_path: str | None, selector: str) -> list[str]:
    """Reject a directory node's skip (retain it), cascading with child-override."""
    cfg, conn = open_catalog(config_path)
    try:
        slug, dir_ = parse_selector(selector)
        if dir_ is None:
            raise click.ClickException(
                f"reject needs a directory: '<slug>:<dir>'. Got '{selector}'."
            )
        drive_id = resolve_drive(conn, slug)

        # reject-keep carries no skip reason (it keeps); record → rematerialize →
        # emit, all one atomic transition so the status change and its audit event
        # cannot diverge (FR-R4, DD-7).
        decisions.record_decision(
            conn, drive_id, dir_, "reject-keep", None, "manual", None
        )
        objs, byts = decisions.materialize_skips(conn, drive_id)
        events.emit(
            conn,
            "disposition-reject",
            slug,
            {
                "dir": dir_,
                "verdict": "reject-keep",
                "objects_skipped": objs,
                "bytes_skipped": byts,
            },
        )
        conn.commit()

        lines = [
            f"Rejected skip for '{dir_}' on '{slug}' (subtree retained); "
            f"{objs} objects, {byts} bytes remain skip-approved on the drive."
        ]
        lines.extend(manifest.render(conn, drive_id, slug))
        return lines
    finally:
        conn.close()
