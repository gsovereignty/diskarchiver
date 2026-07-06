"""``scan`` — read-only BLAKE3 walk of a bound volume into the catalog (FR-S*).

Resolves the scan target ONLY from the persisted ``drives.mount_point`` binding
(B1/FR-D3a, T-02-02) — never a fresh identity guess — and refuses when no binding
is present. Opens a ``scans`` generation row, runs the Plan 01-02 pipeline through
the single writer, then completes the ``scans`` row and marks the drive
``scanned``. Emits a ``scan`` event (T-02-05).

Concurrency note: the ``scans`` row is committed before the writer thread starts,
and this (main) thread never touches the connection while the writer owns it —
the single-writer discipline is preserved.
"""

from __future__ import annotations

import click

from .. import __version__, events
from ..catalog.writer import CatalogWriter
from ..scan import hasher, pipeline
from . import open_catalog, resolve_platform


def run(config_path: str | None, slug: str) -> list[str]:
    cfg, conn = open_catalog(config_path)
    try:
        row = conn.execute(
            "SELECT id, mount_point FROM drives WHERE slug=?", (slug,)
        ).fetchone()
        if row is None:
            raise click.ClickException(f"no registered drive with slug '{slug}'.")
        drive_id, mount_point = row
        if not mount_point:
            raise click.ClickException(
                f"drive '{slug}' has no confirmed attachment binding — "
                f"run 'attach <path> --confirm {slug}' first (FR-D3a)."
            )

        platform = resolve_platform()

        started = events.utc_now()
        scan_id = conn.execute(
            "INSERT INTO scans (drive_id, started_at, status, tool_version) VALUES (?,?,?,?)",
            (drive_id, started, "running", __version__),
        ).lastrowid
        conn.commit()

        cutoff = int(
            cfg.pipeline.get(
                "blake3_multithread_cutoff_bytes", hasher.DEFAULT_MULTITHREAD_CUTOFF_BYTES
            )
        )
        writer = CatalogWriter(
            conn,
            batch_rows=int(cfg.pipeline.get("batch_rows", 500)),
            batch_seconds=float(cfg.pipeline.get("batch_seconds", 5.0)),
        )
        writer.start()
        try:
            stats = pipeline.scan_drive(
                writer,
                drive_id=drive_id,
                scan_id=scan_id,
                root=mount_point,
                platform=platform,
                cutoff_bytes=cutoff,
            )
        finally:
            writer.close()

        finished = events.utc_now()
        conn.execute(
            "UPDATE scans SET finished_at=?, status=?, files_seen=?, bytes_hashed=?, errors=? "
            "WHERE id=?",
            (finished, "complete", stats.files_seen, stats.bytes_hashed, stats.errors, scan_id),
        )
        conn.execute(
            "UPDATE drives SET status=?, updated_at=? WHERE id=?", ("scanned", finished, drive_id)
        )
        events.emit(
            conn,
            "scan",
            slug,
            {
                "scan_id": scan_id,
                "files_seen": stats.files_seen,
                "bytes_hashed": stats.bytes_hashed,
                "errors": stats.errors,
            },
        )
        conn.commit()

        return [
            f"Scanned '{slug}': {stats.files_seen} files seen, "
            f"{stats.bytes_hashed} bytes hashed, {stats.errors} errors."
        ]
    finally:
        conn.close()
