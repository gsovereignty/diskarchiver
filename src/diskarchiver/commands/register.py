"""``register`` — capture volume identity + a mandatory physical description.

FR-D1: capture UUID, label, fs, capacity AND **free space** (B2), media class,
plus a mandatory physical description. FR-D2/D-03: auto-suggest a permanent slug
from label + media class, accept a ``--slug`` override, and validate uniqueness
in BOTH cases. D-04: print a one-line sticker suggestion. Creates one ``devices``
row + one ``drives`` row (§10.2.1) and emits a ``register`` event (T-02-05).
"""

from __future__ import annotations

import os

import click

from .. import __version__, events
from . import open_catalog, resolve_platform, slug_taken, slugify, unique_slug


def run(config_path: str | None, path: str, description: str, slug: str | None) -> list[str]:
    _ = __version__  # tool version reserved for future event detail
    cfg, conn = open_catalog(config_path)
    try:
        platform = resolve_platform()
        identity = platform.volume_identity(path)

        if slug:
            chosen = slug
            if slug_taken(conn, chosen):
                raise click.ClickException(
                    f"slug '{chosen}' is already in use — choose another (D-03)."
                )
        else:
            chosen = unique_slug(conn, slugify(identity.label, identity.media_kind))

        fs_signature = "|".join(
            str(x) for x in (identity.fs_type, identity.label, identity.capacity_bytes)
        )
        now = events.utc_now()
        device_id = conn.execute(
            "INSERT INTO devices (slug, physical_desc, hw_serial, created_at, updated_at) "
            "VALUES (?,?,?,?,?)",
            (chosen, description, identity.hw_serial, now, now),
        ).lastrowid
        conn.execute(
            "INSERT INTO drives (device_id, slug, volume_uuid, fs_signature, label, fs_type, "
            "capacity_bytes, free_bytes, media_kind, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                device_id,
                chosen,
                identity.uuid,
                fs_signature,
                identity.label,
                identity.fs_type,
                identity.capacity_bytes,
                identity.free_bytes,
                identity.media_kind,
                now,
                now,
            ),
        )
        events.emit(
            conn,
            "register",
            chosen,
            {
                "path": os.fspath(path),
                "uuid": identity.uuid,
                "capacity_bytes": identity.capacity_bytes,
                "free_bytes": identity.free_bytes,
                "media_kind": identity.media_kind,
            },
        )
        conn.commit()

        return [
            f"Registered '{chosen}' (catalog device d{device_id}); "
            f"free {identity.free_bytes} bytes.",
            f'Sticker: write "{chosen}  d{device_id}" on the drive.',
        ]
    finally:
        conn.close()
