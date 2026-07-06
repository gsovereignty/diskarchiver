"""``attach`` — mandatory human identification + persist the binding (FR-D3/D3a).

The G5 safety gate. On every attach the tool obtains the mounted volume's identity
via the Platform adapter, proposes the best catalog match
(:func:`~diskarchiver.identity.propose_match`), and — unless ``--confirm <slug>``
is given for scripting (D-02) — presents the proposal + identity signals and makes
the human **confirm / correct / new** (never silent, FR-D3). Before binding it runs
:func:`~diskarchiver.identity.detect_contradiction`; on a reformat/swap
contradiction it BLOCKS, refuses to bind, and leaves any existing
``drives.mount_point`` UNCHANGED (FR-D3a). On a confirmed, non-contradictory
identity it attempts a best-effort read-only remount (recording ``enforced_by``,
R-OQ3), PERSISTS the ``mount_point`` + ``attached_at`` binding (B1 — the trusted
target ``scan`` resolves against, T-02-02), and emits an ``attach`` event capturing
the human decision + ``enforced_by`` (FR-D3/FR-R2, T-02-05/T-03-03).
"""

from __future__ import annotations

import os
import sqlite3

import click

from .. import events
from ..identity import detect_contradiction, propose_match
from ..scan import health
from . import open_catalog, resolve_platform
from .register import create_drive

_DRIVE_KEYS = (
    "id",
    "slug",
    "volume_uuid",
    "fs_signature",
    "label",
    "fs_type",
    "capacity_bytes",
    "mount_point",
)
_DRIVE_COLS = ", ".join(_DRIVE_KEYS)


def _drive_dict(row: tuple | None) -> dict | None:
    return dict(zip(_DRIVE_KEYS, row, strict=True)) if row is not None else None


def _load_drives(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(f"SELECT {_DRIVE_COLS} FROM drives").fetchall()
    return [_drive_dict(r) for r in rows]


def _find_drive(conn: sqlite3.Connection, slug: str) -> dict | None:
    row = conn.execute(f"SELECT {_DRIVE_COLS} FROM drives WHERE slug=?", (slug,)).fetchone()
    return _drive_dict(row)


def _echo_identity(identity) -> None:
    click.echo("Observed identity:")
    click.echo(f"  VolumeUUID: {identity.uuid}")
    click.echo(f"  Label:      {identity.label}")
    click.echo(f"  Filesystem: {identity.fs_type}")
    click.echo(f"  Capacity:   {identity.capacity_bytes} bytes")


def _interactive_attach(conn: sqlite3.Connection, identity) -> tuple[dict, str]:
    """Run the D-02 confirm / correct / new prompt; return (drive_record, decision)."""
    _echo_identity(identity)
    proposal = propose_match(identity, _load_drives(conn))

    if proposal is not None:
        click.echo(f"Proposed match: '{proposal.slug}' (matched by {proposal.matched_by}).")
        decision = click.prompt(
            "Confirm this match, correct to another drive, or register new?",
            type=click.Choice(["confirm", "correct", "new"]),
            default="confirm",
        )
    else:
        click.echo("No catalog match for this volume.")
        decision = click.prompt(
            "Correct to an existing drive, or register new?",
            type=click.Choice(["correct", "new"]),
            default="new",
        )

    if decision == "confirm":
        return proposal.record, "confirm"

    if decision == "correct":
        slug = click.prompt("Enter the slug of the correct drive")
        drive = _find_drive(conn, slug)
        if drive is None:
            raise click.ClickException(f"no registered drive with slug '{slug}'.")
        return drive, "correct"

    # decision == "new": register a fresh drive from the observed identity.
    description = click.prompt("Physical description for the new drive")
    slug = click.prompt("Slug (blank to auto-suggest)", default="", show_default=False)
    _dev, _drv, chosen = create_drive(conn, identity, description, slug or None)
    return _find_drive(conn, chosen), "new"


def run(
    config_path: str | None,
    path: str,
    confirm_slug: str | None,
    accept_risk: bool = False,
) -> list[str]:
    cfg, conn = open_catalog(config_path)
    try:
        platform = resolve_platform()
        identity = platform.volume_identity(path)

        if confirm_slug:
            drive = _find_drive(conn, confirm_slug)
            if drive is None:
                raise click.ClickException(
                    f"no registered drive with slug '{confirm_slug}' — run 'register' first."
                )
            decision = "confirm"
        else:
            drive, decision = _interactive_attach(conn, identity)

        # Contradiction gate (FR-D3a): a reformatted/swapped drive BLOCKS and the
        # existing binding is left untouched — never auto-resolved (T-03-01).
        contradiction = detect_contradiction(identity, drive)
        if contradiction is not None:
            events.emit(
                conn,
                "attach-blocked",
                drive["slug"],
                {"reason": "identity-contradiction", "fields": list(contradiction.fields)},
            )
            conn.commit()  # audit the blocked attempt; mount_point is NOT touched.
            raise click.ClickException(
                f"BLOCKED: identity contradiction for '{drive['slug']}' — "
                f"{contradiction.summary()}. Binding left unchanged; resolve the "
                f"drive identity before attaching (FR-D3a)."
            )

        ro = platform.mount_source_readonly(path)
        mount_point = os.fspath(path)
        now = events.utc_now()

        # SMART at attach (FR-D5, best-effort). Tri-state — 'unavailable' is warned
        # and continued (D-11), NEVER treated as healthy (G-13); 'prefail' warns
        # prominently and gates scanning behind --accept-risk. The result and any
        # waiver are recorded on the attach session (event-logged, D-10/FR-R2).
        #
        # Resolve the BACKING block-device node first (FR-D5): smartctl needs a
        # /dev/disk* node, not the /Volumes/... mount path. resolve_device_node
        # reads it via a read-only diskutil call (NFR-1/G5) and returns None when it
        # cannot resolve — query_smart(None) is then 'unavailable' (fail-safe).
        device_node = platform.resolve_device_node(mount_point)
        smart = platform.query_smart(device_node)
        smart_status = smart.status
        prefail = health.smart_blocks_scan(smart_status)

        conn.execute(
            "UPDATE drives SET mount_point=?, attached_at=?, updated_at=? WHERE id=?",
            (mount_point, now, now, drive["id"]),
        )
        events.emit(
            conn,
            "attach",
            drive["slug"],
            {
                "mount_point": mount_point,
                "device_node": device_node,
                "decision": decision,
                "enforced_by": ro.enforced_by,
                "mechanism": ro.mechanism,
                "smart": smart_status,
                "accept_risk": bool(accept_risk),
            },
        )
        if accept_risk:
            # A session-scoped, event-logged waiver (D-10): a fresh attach without
            # --accept-risk re-arms full monitoring.
            events.emit(
                conn,
                "accept-risk",
                drive["slug"],
                {"scope": "session", "smart": smart_status},
            )
        if prefail:
            # Prominent SMART prefail — flag the physical device suspect.
            (device_id,) = conn.execute(
                "SELECT device_id FROM drives WHERE id=?", (drive["id"],)
            ).fetchone()
            conn.execute(
                "UPDATE devices SET health=?, updated_at=? WHERE id=?",
                ("suspect", now, device_id),
            )
        conn.commit()

        lines = [
            f"Attached '{drive['slug']}' at {mount_point} "
            f"(decision={decision}, read-only enforced_by={ro.enforced_by})."
        ]
        lines.append(f"SMART: {smart_status}.")
        if prefail and not accept_risk:
            lines.append(
                "WARNING: SMART reports PREFAIL — this drive is failing. Scanning is "
                f"blocked until you re-attach with '--accept-risk' (attach {mount_point} "
                f"--confirm {drive['slug']} --accept-risk)."
            )
        elif accept_risk:
            lines.append(
                "Health waiver ACTIVE for this session (--accept-risk): halts are "
                "suppressed until the next fresh attach (D-10)."
            )
        return lines
    finally:
        conn.close()
