"""``attach`` — confirm identity and persist the mount-point binding (FR-D3/D3a).

M0 thin slice: a ``--confirm <slug>`` binds a known drive to the mount point at
``path`` (the full interactive confirm/contradiction flow is Plan 01-03, D-02).
Attempts a best-effort read-only remount and records ``enforced_by`` (R-OQ3,
T-02-04), then PERSISTS the confirmed binding by setting ``drives.mount_point`` +
``drives.attached_at`` (B1) — this is the trusted target ``scan`` resolves
against (T-02-02). Emits an ``attach`` event (T-02-05).
"""

from __future__ import annotations

import os

import click

from .. import events
from . import open_catalog, resolve_platform


def run(config_path: str | None, path: str, confirm_slug: str | None) -> list[str]:
    cfg, conn = open_catalog(config_path)
    try:
        if not confirm_slug:
            raise click.ClickException(
                "attach requires --confirm <slug> in M0 "
                "(interactive identity confirmation is Plan 01-03)."
            )
        row = conn.execute(
            "SELECT id FROM drives WHERE slug=?", (confirm_slug,)
        ).fetchone()
        if row is None:
            raise click.ClickException(
                f"no registered drive with slug '{confirm_slug}' — run 'register' first."
            )
        drive_id = row[0]

        platform = resolve_platform()
        ro = platform.mount_source_readonly(path)

        mount_point = os.fspath(path)
        now = events.utc_now()
        conn.execute(
            "UPDATE drives SET mount_point=?, attached_at=?, updated_at=? WHERE id=?",
            (mount_point, now, now, drive_id),
        )
        events.emit(
            conn,
            "attach",
            confirm_slug,
            {"mount_point": mount_point, "enforced_by": ro.enforced_by, "mechanism": ro.mechanism},
        )
        conn.commit()

        return [
            f"Attached '{confirm_slug}' at {mount_point} "
            f"(read-only enforced_by={ro.enforced_by})."
        ]
    finally:
        conn.close()
