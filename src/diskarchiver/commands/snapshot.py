"""``snapshot`` verb — explicit crash-safe catalog snapshot (FR-I6, NFR-5, D2-21).

Mirrors the ``commands/scan.py`` lifecycle: open the catalog via
:func:`open_catalog`, run the mutation, and surface user errors as
:class:`click.ClickException` (never a raw sqlite/traceback). The heavy lifting —
``backup()`` → LOCAL temp → ``integrity_check`` → atomic-rename → rotation — lives
in :mod:`diskarchiver.snapshot`; this command is the manual (``trigger="manual"``)
entry point. The auto-trigger on drive advance to ``ingested`` (D2-21) reuses the
same :func:`diskarchiver.snapshot.snapshot_catalog` callable with
``trigger="drive-ingested"``; 02-13 wires that call SITE inside ``commands/ingest.py``.

The destination is a plain mounted directory supplied at runtime (DD-9/NFR-10) —
NOT a config key — so the tool assumes no storage topology.
"""

from __future__ import annotations

import os

import click

from .. import snapshot as snapshot_mod
from . import open_catalog


def run(
    config_path: str | None,
    dest: str | None,
    keep: int = snapshot_mod.DEFAULT_KEEP,
) -> list[str]:
    """Publish a verified catalog snapshot to the runtime-supplied ``dest`` directory."""
    if not dest:
        raise click.ClickException(
            "snapshot requires a destination directory — "
            "run 'snapshot <dest-dir>' (a plain mounted directory, DD-9)."
        )
    if not os.path.isdir(dest):
        raise click.ClickException(
            f"snapshot destination '{dest}' does not exist or is not a directory."
        )

    cfg, conn = open_catalog(config_path)
    try:
        result = snapshot_mod.snapshot_catalog(
            cfg.catalog_path, dest, keep=keep, trigger="manual", conn=conn
        )
    except snapshot_mod.SnapshotError as exc:
        # Block-on-HIGH (T-02-11-01): the destination last-good is untouched; the
        # operator sees a clean error, never a raw sqlite traceback.
        raise click.ClickException(
            f"snapshot failed verification and was NOT published ({exc}); "
            f"the previous good snapshot on the destination is intact."
        ) from exc
    finally:
        conn.close()

    kept = result["kept"]
    return [
        f"Snapshot published: {result['path']}",
        f"Method: {result['method']}; retained {len(kept)} snapshot(s) on the destination.",
    ]
