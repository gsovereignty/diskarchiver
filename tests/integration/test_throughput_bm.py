"""NFR-3 throughput + writer-rate benchmark (SPEC §9 / §15 M0 gate, hardware-only).

This benchmark is marked ``hardware``/``benchmark`` so the quick and full CI runs
(``-m "not slow and not hardware"``) never execute it; the operator runs it by
hand against real drives per ``01-VALIDATION.md``. It asserts the NFR-3 envelope:

* **single-drive sustained scan** ≥ 250 MB/s on a USB3 SSD, with a soft ``b3sum``
  + ``cp`` baseline comparison (the *drive*, not the tool, should be the
  bottleneck — the tool must stay within a small factor of raw copy/hash);
* **aggregate catalog writer rate** ≥ 5 000 rows/s (batched inserts);
* **two drives scanning concurrently** each sustaining sequential read speed
  (the SPEC §15 M0 gate).

Source drives are supplied via environment variables so the operator points the
benchmark at real hardware; every test SKIPS cleanly (never fails/errors) when
its variables are absent. Measured numbers are printed so the baked B1/Q-6
pipeline defaults (128 MiB buffer, 500-row/5 s batch, BLAKE3 multithread cutoff,
reader concurrency) can be retuned this phase (D-15, A4).

    DISKARCHIVER_BM_DRIVE1=/Volumes/ssd-a \
    DISKARCHIVER_BM_DRIVE2=/Volumes/ssd-b \
    uv run pytest -m hardware tests/integration/test_throughput_bm.py -s
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from diskarchiver.catalog import db, migrations
from diskarchiver.catalog.writer import CatalogWriter
from diskarchiver.platform import get_platform
from diskarchiver.scan import pipeline

pytestmark = [pytest.mark.hardware, pytest.mark.benchmark]

# NFR-3 thresholds (SPEC §9). MB/s here is decimal megabytes (10^6) to match how
# drive vendors and ``b3sum``/``cp`` baselines quote sequential throughput.
MIN_MB_PER_S = 250.0
MIN_WRITER_ROWS_PER_S = 5_000
_MB = 1_000_000

DRIVE1_ENV = "DISKARCHIVER_BM_DRIVE1"
DRIVE2_ENV = "DISKARCHIVER_BM_DRIVE2"
DEST_ENV = "DISKARCHIVER_BM_DEST"  # optional destination for the writer-rate catalog


def _require_drive(env: str) -> str:
    """Return a real, existing drive path from ``env`` or SKIP cleanly."""
    val = os.environ.get(env)
    if not val:
        pytest.skip(f"set {env} to a real drive mount path to run the NFR-3 benchmark")
    if not os.path.isdir(val):
        pytest.skip(f"{env}={val!r} is not a directory; point it at a mounted drive")
    return val


def _fresh_catalog(dest_dir: Path) -> tuple[str, int, int, int]:
    """Create a catalog under ``dest_dir`` with one device/drive/scan; return ids."""
    catalog_path = dest_dir / "bm-catalog.sqlite"
    if catalog_path.exists():
        catalog_path.unlink()
    conn = db.connect(os.fspath(catalog_path))
    migrations.apply(conn)
    now = "2026-07-06T00:00:00Z"
    device_id = conn.execute(
        "INSERT INTO devices (slug, physical_desc, created_at, updated_at) VALUES (?,?,?,?)",
        ("bm-dev", "benchmark drive", now, now),
    ).lastrowid
    drive_id = conn.execute(
        "INSERT INTO drives (device_id, slug, media_kind, created_at, updated_at) "
        "VALUES (?,?,?,?,?)",
        (device_id, "bm-drive", "flash", now, now),
    ).lastrowid
    scan_id = conn.execute(
        "INSERT INTO scans (drive_id, started_at, status, tool_version) VALUES (?,?,?,?)",
        (drive_id, now, "running", "bm"),
    ).lastrowid
    conn.commit()
    conn.close()
    return os.fspath(catalog_path), device_id, drive_id, scan_id


def _scan_measure(root: str, dest_dir: Path) -> tuple[float, int, int]:
    """Scan ``root`` fully; return (elapsed_s, bytes_hashed, files_seen)."""
    catalog_path, _dev, drive_id, scan_id = _fresh_catalog(dest_dir)
    conn = db.connect(catalog_path)
    writer = CatalogWriter(conn)
    writer.start()
    t0 = time.perf_counter()
    try:
        stats = pipeline.scan_drive(
            writer,
            drive_id=drive_id,
            scan_id=scan_id,
            root=root,
            platform=get_platform(),
            sniff_signals=False,  # isolate raw read+hash throughput
        )
    finally:
        writer.close()
        conn.close()
    elapsed = time.perf_counter() - t0
    return elapsed, stats.bytes_hashed, stats.files_seen


def _baseline_hash_copy(root: str, dest_dir: Path) -> float | None:
    """Rough raw ``b3sum``/``cp`` baseline MB/s over the tree, or None if unavailable.

    Uses whichever of ``b3sum`` / ``cp`` is present; returns the read-side MB/s so
    the tool's scan can be compared against the hardware's raw ceiling.
    """
    total = sum(f.stat().st_size for f in Path(root).rglob("*") if f.is_file())
    if total == 0:
        return None
    b3 = shutil.which("b3sum")
    if b3 is not None:
        files = [os.fspath(f) for f in Path(root).rglob("*") if f.is_file()]
        t0 = time.perf_counter()
        subprocess.run([b3, *files], stdout=subprocess.DEVNULL, check=False)
        elapsed = time.perf_counter() - t0
        return total / _MB / elapsed if elapsed > 0 else None
    return None


def test_single_drive_sustains_250_mb_s(tmp_path):
    root = _require_drive(DRIVE1_ENV)
    dest = Path(os.environ.get(DEST_ENV, os.fspath(tmp_path)))

    elapsed, bytes_hashed, files = _scan_measure(root, dest)
    if bytes_hashed == 0:
        pytest.skip(f"{DRIVE1_ENV} has no readable files to hash")
    mb_s = bytes_hashed / _MB / elapsed

    baseline = _baseline_hash_copy(root, dest)
    print(
        f"\n[NFR-3 single] {files} files, {bytes_hashed} bytes in {elapsed:.2f}s = "
        f"{mb_s:.1f} MB/s (baseline b3sum ~{baseline if baseline else 'n/a'} MB/s)"
    )

    assert mb_s >= MIN_MB_PER_S, f"single-drive {mb_s:.1f} MB/s < {MIN_MB_PER_S} MB/s (NFR-3)"
    if baseline:
        # The tool must stay within a small factor of the raw hardware ceiling —
        # the drive, not the pipeline, should be the bottleneck.
        assert mb_s >= 0.5 * baseline, f"tool {mb_s:.1f} MB/s << baseline {baseline:.1f} MB/s"


def test_writer_sustains_5k_rows_per_s(tmp_path):
    # Gate on a real drive so the file skips cleanly without hardware env vars.
    _require_drive(DRIVE1_ENV)
    dest = Path(os.environ.get(DEST_ENV, os.fspath(tmp_path)))

    catalog_path, _dev, drive_id, scan_id = _fresh_catalog(dest)
    conn = db.connect(catalog_path)
    writer = CatalogWriter(conn)

    n_rows = 60_000
    rows = [
        (drive_id, scan_id, scan_id, f"bench/f{i:06d}.dat", None, 4096, None, None,
         b"\x00" * 32, None, None, None, 0, None, None)
        for i in range(n_rows)
    ]
    writer.start()
    t0 = time.perf_counter()
    try:
        for chunk in range(0, n_rows, 1000):
            writer.submit(pipeline.FILE_UPSERT_SQL, rows[chunk:chunk + 1000])
    finally:
        writer.close()
    elapsed = time.perf_counter() - t0
    conn.close()

    rows_per_s = n_rows / elapsed
    print(f"\n[NFR-3 writer] {n_rows} rows in {elapsed:.2f}s = {rows_per_s:.0f} rows/s")
    assert rows_per_s >= MIN_WRITER_ROWS_PER_S, (
        f"writer {rows_per_s:.0f} rows/s < {MIN_WRITER_ROWS_PER_S} rows/s (NFR-3)"
    )


def test_two_drives_concurrent_sustain_read_speed(tmp_path):
    root1 = _require_drive(DRIVE1_ENV)
    root2 = _require_drive(DRIVE2_ENV)

    dest1 = tmp_path / "d1"
    dest2 = tmp_path / "d2"
    dest1.mkdir()
    dest2.mkdir()

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_scan_measure, root1, dest1)
        f2 = pool.submit(_scan_measure, root2, dest2)
        e1, b1, n1 = f1.result()
        e2, b2, n2 = f2.result()

    if b1 == 0 or b2 == 0:
        pytest.skip("both benchmark drives must hold readable files")

    mb1 = b1 / _MB / e1
    mb2 = b2 / _MB / e2
    print(
        f"\n[NFR-3 concurrent] drive1 {mb1:.1f} MB/s ({n1} files), "
        f"drive2 {mb2:.1f} MB/s ({n2} files)"
    )

    # SPEC §15 M0 gate: two real drives scanning concurrently each sustain
    # sequential read speed — the single writer must not throttle either drive.
    assert mb1 >= MIN_MB_PER_S, f"drive1 concurrent {mb1:.1f} MB/s < {MIN_MB_PER_S} (NFR-3)"
    assert mb2 >= MIN_MB_PER_S, f"drive2 concurrent {mb2:.1f} MB/s < {MIN_MB_PER_S} (NFR-3)"
