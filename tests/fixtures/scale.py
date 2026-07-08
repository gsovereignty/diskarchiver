"""Benchmark-gated scale catalog generator (Phase 2 / M1, NFR-4).

:func:`generate_scale_catalog` bulk-inserts a parametrized number of ``files``
rows across a fixed number of drives with a *controlled duplicate factor*: the
synthetic content hash for row ``i`` is ``(i % n_unique).to_bytes(32, "big")``,
so exactly ``n_unique`` distinct object hashes recur and the duplicate factor is
``n_files / n_unique``. No bytes are written to disk — the hashes are synthetic,
so this is pure catalog rows and stays fast even at large ``n_files``.

Scale discipline (threat register T-02.3-02): this is a FACTORY FUNCTION. It is
never an autouse fixture and is never invoked at full scale at module import.
The full-scale invocation (``n_files`` = 10M rows, ``n_unique`` = 4M objects)
belongs ONLY inside a ``@pytest.mark.benchmark`` test (02-15), so a default
``uv run pytest -m "not benchmark"`` run never pays the cost. The ``analyze``
option runs ``ANALYZE`` + ``PRAGMA optimize`` after the bulk load for NFR-4
realism (index stats after a bulk ingest — RESEARCH Pitfall 5).
"""

from __future__ import annotations

import sqlite3

from diskarchiver.scan.pipeline import FILE_UPSERT_SQL

from .multi_drive import seed_drive

# Rows per executemany batch, with a commit between batches so the WAL never
# grows unbounded during a large bulk load.
_BATCH = 5_000

# Fixed per-row size for the synthetic objects (bytes). Duplicate rows share a
# hash and therefore a size, so objects.size is well-defined.
_ROW_SIZE = 4_096


def generate_scale_catalog(
    conn: sqlite3.Connection,
    *,
    n_files: int,
    n_unique: int,
    n_drives: int = 10,
    analyze: bool = False,
) -> None:
    """Bulk-insert ``n_files`` synthetic ``files`` rows over ``n_drives`` drives.

    Exactly ``n_unique`` distinct 32-byte object hashes recur (row ``i`` gets
    ``(i % n_unique).to_bytes(32, "big")``), giving a controlled duplicate
    factor of ``n_files / n_unique``. The required ``devices``/``drives``/``scans``
    rows are seeded first via :func:`multi_drive.seed_drive`. After the bulk
    load, ``objects`` is populated from the distinct hashes. When ``analyze`` is
    set, ``ANALYZE`` + ``PRAGMA optimize`` run so the planner has fresh index
    statistics (NFR-4 realism). Nothing is written to the filesystem.
    """
    if n_unique < 1 or n_unique > n_files:
        raise ValueError("n_unique must be in 1..n_files")
    if n_drives < 1:
        raise ValueError("n_drives must be >= 1")

    drive_scan: list[tuple[int, int]] = []
    for i in range(n_drives):
        _dev, drive_id, scan_id = seed_drive(
            conn, slug=f"scale-{i:03d}", source_root=None  # type: ignore[arg-type]
        )
        drive_scan.append((drive_id, scan_id))

    batch: list[tuple] = []
    for i in range(n_files):
        drive_id, scan_id = drive_scan[i % n_drives]
        digest = (i % n_unique).to_bytes(32, "big")
        # FILE_UPSERT_SQL column order: drive_id, first_scan_id, scan_id, path,
        # path_raw, size, mtime, birthtime, hash, mime, kind, exif, flags, error,
        # excluded_reason. path is globally unique so UNIQUE(drive_id, path) never
        # collides.
        batch.append(
            (
                drive_id,
                scan_id,
                scan_id,
                f"scale/f{i:09d}.dat",
                None,
                _ROW_SIZE,
                None,
                None,
                digest,
                None,
                None,
                None,
                0,
                None,
                None,
            )
        )
        if len(batch) >= _BATCH:
            conn.executemany(FILE_UPSERT_SQL, batch)
            conn.commit()
            batch.clear()
    if batch:
        conn.executemany(FILE_UPSERT_SQL, batch)
        conn.commit()

    conn.execute(
        "INSERT INTO objects(hash, size) "
        "SELECT DISTINCT hash, size FROM files WHERE hash IS NOT NULL "
        "ON CONFLICT(hash) DO NOTHING"
    )
    conn.commit()

    if analyze:
        conn.execute("ANALYZE")
        conn.execute("PRAGMA optimize")
        conn.commit()
