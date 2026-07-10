"""``register`` — capture volume identity + a mandatory physical description.

FR-D1: capture UUID, label, fs, capacity AND **free space** (B2), media class,
plus a **mandatory** free-text physical description (refused when empty). FR-D2/
D-03: auto-suggest a permanent slug from label + media class, accept a ``--slug``
override, and validate uniqueness in BOTH cases. D-04: print a one-line sticker
suggestion. Creates one ``devices`` row + one ``drives`` row (§10.2.1) and emits a
``register`` event (T-02-05).

The core insert is factored into :func:`create_drive` so the interactive
``attach`` "register new" branch (Plan 01-03, D-02) creates a drive by the exact
same rule (single fs_signature definition, single uniqueness check).
"""

from __future__ import annotations

import os
import sqlite3

import click

from .. import __version__, events
from ..identity import fs_signature
from ..platform.base import VolumeIdentity
from . import open_catalog, resolve_platform, slug_taken, slugify, unique_slug


def create_drive(
    conn: sqlite3.Connection,
    identity: VolumeIdentity,
    description: str,
    slug: str | None,
) -> tuple[int, int, str]:
    """Insert one device + one drive from ``identity`` (no commit; caller commits).

    Enforces the FR-D1 mandatory non-empty physical description and D-03 slug
    uniqueness, stores the canonical :func:`~diskarchiver.identity.fs_signature`
    so ``propose_match`` can later match no-UUID media, and emits a ``register``
    event. Returns ``(device_id, drive_id, chosen_slug)``.
    """
    if not description or not description.strip():
        raise click.ClickException(
            "register requires a non-empty physical description (FR-D1) — "
            "e.g. 'black WD 1TB, sticker: photos 2013'."
        )
    description = description.strip()

    if slug:
        chosen = slug
        if slug_taken(conn, chosen):
            raise click.ClickException(
                f"slug '{chosen}' is already in use — choose another (D-03)."
            )
    else:
        chosen = unique_slug(conn, slugify(identity.label, identity.media_kind))

    signature = fs_signature(identity)
    now = events.utc_now()
    device_id = conn.execute(
        "INSERT INTO devices (slug, physical_desc, hw_serial, created_at, updated_at) "
        "VALUES (?,?,?,?,?)",
        (chosen, description, identity.hw_serial, now, now),
    ).lastrowid
    drive_id = conn.execute(
        "INSERT INTO drives (device_id, slug, volume_uuid, fs_signature, label, fs_type, "
        "capacity_bytes, free_bytes, media_kind, created_at, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (
            device_id,
            chosen,
            identity.uuid,
            signature,
            identity.label,
            identity.fs_type,
            identity.capacity_bytes,
            identity.free_bytes,
            identity.media_kind,
            now,
            now,
        ),
    ).lastrowid
    events.emit(
        conn,
        "register",
        chosen,
        {
            "uuid": identity.uuid,
            "capacity_bytes": identity.capacity_bytes,
            "free_bytes": identity.free_bytes,
            "media_kind": identity.media_kind,
        },
    )
    return device_id, drive_id, chosen


def _pick_volume(candidates: list) -> object:
    """Render the numbered candidate picker and return the selected candidate (FR-D2).

    One row per candidate showing the distinguishing columns — mount, label,
    fs_type, capacity, free space and media_kind — then a 1-based bounded prompt.
    """
    click.echo("Mounted candidate volumes:")
    for i, cand in enumerate(candidates, start=1):
        ident = cand.identity
        click.echo(
            f"  {i}. {cand.mount}  "
            f"label={ident.label}  fs={ident.fs_type}  "
            f"capacity={ident.capacity_bytes}  free={ident.free_bytes}  "
            f"media={ident.media_kind}"
        )
    index = click.prompt(
        "Select a volume to register",
        type=click.IntRange(1, len(candidates)),
    )
    return candidates[index - 1]


def run(
    config_path: str | None,
    path: str | None,
    description: str | None,
    slug: str | None,
) -> list[str]:
    _ = __version__  # tool version reserved for future event detail
    cfg, conn = open_catalog(config_path)
    try:
        platform = resolve_platform()

        if path is None:
            # Interactive-by-default: enumerate mounted candidates (READ-ONLY,
            # DD-11 — no /Volumes handling here) and let the user pick one, reusing
            # the enumerated identity (no second probe → one identity definition).
            candidates = platform.list_volumes()
            if not candidates:
                raise click.ClickException(
                    "no candidate volumes are mounted — plug in / mount a drive "
                    "and try again, or pass an explicit mount path "
                    '(register <path> "<description>").'
                )
            selected = _pick_volume(candidates)
            identity = selected.identity
            chosen_mount = selected.mount
        else:
            # Explicit-path scripting escape: unchanged behavior.
            identity = platform.volume_identity(path)
            chosen_mount = path

        if description is None:
            description = click.prompt("Physical description for this drive")

        device_id, _drive_id, chosen = create_drive(conn, identity, description, slug)

        events.emit(conn, "register-path", chosen, {"path": os.fspath(chosen_mount)})
        conn.commit()

        return [
            f"Registered '{chosen}' (catalog device d{device_id}); "
            f"free {identity.free_bytes} bytes.",
            f'Sticker: write "{chosen}  d{device_id}" on the drive.',
        ]
    finally:
        conn.close()
