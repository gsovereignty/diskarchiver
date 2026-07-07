"""NFR-13 multi-volume concurrency gate — ≥3 pipelines through ONE writer.

SPEC §15 crit 5 / NFR-13 / §11.1: N attached volumes are scanned by N concurrent
``capture_drive`` pipelines that all funnel through the ONE process-wide
``CatalogWriter`` (a second write connection would trigger the ``SQLITE_BUSY``
storm T-02.15-01), scale to ≤1.3× the slowest single drive, and are isolated —
one slow/erroring drive halts ONLY itself (per-drive ``HealthMonitor``, §11.1),
never stalling a sibling.

Three guards:

* :func:`test_three_pipeline_scaling_under_1_3x` (``benchmark`` — timing sensitive)
  measures the slowest drive's solo elapsed, then runs all three concurrently and
  asserts ``concurrent <= 1.30 * slowest_solo``. Per-drive read time is controlled
  deterministically through the injected ``hash_fn`` seam (a fixed per-call sleep),
  so the test measures the scheduler/writer, not real disk throughput.
* :func:`test_slow_or_bad_drive_does_not_stall_others` (UNMARKED, samples every
  commit) injects an error-storm ``hash_fn`` on ONE drive wired to its own
  ``HealthMonitor``; that drive halts itself while the other two complete every row.
* :func:`test_single_writer_holds_under_concurrency` (UNMARKED) asserts exactly one
  write connection served all pipelines — ``db.connect`` is called exactly once —
  encoding the "never open a second write connection" invariant as an executable
  guard so a per-drive-connection regression fails the build.

True media throughput can only be confirmed on real drives — recorded as an
end-of-phase human-check (see the plan's <human_verification>).
"""

from __future__ import annotations

import errno
import os
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from diskarchiver import config as config_mod
from diskarchiver.catalog import db, migrations
from diskarchiver.catalog.writer import CatalogWriter
from diskarchiver.scan import capture, health


def _scan_id_for(conn, drive_id: int) -> int:
    return conn.execute(
        "SELECT id FROM scans WHERE drive_id=? ORDER BY id DESC LIMIT 1", (drive_id,)
    ).fetchone()[0]


def _mk_sleep_hash(delay_s: float):
    """A ``hash_fn`` that sleeps a fixed per-call interval, then returns a digest.

    Sleeping releases the GIL, so N such pipelines genuinely overlap — this is how
    we simulate a slow drive's per-read latency without real I/O (parity with
    ``scan_drive``'s injectable hash seam).
    """

    def _hash(abs_path: str, size: int, cutoff: int = 0) -> bytes:
        time.sleep(delay_s)
        return (hash(abs_path) & 0xFFFFFFFF).to_bytes(32, "big")

    return _hash


def _run_pipelines_through_one_writer(conn, drives, hash_fns, platform, *, health_monitors=None):
    """Run one ``capture_drive`` per drive CONCURRENTLY through ONE ``CatalogWriter``.

    ``drives`` is a list of ``GeneratedDrive``; ``hash_fns`` maps ``drive_id`` →
    injected ``hash_fn`` (index-only mode, no CAS — the timing/isolation seam).
    Returns ``{drive_id: CaptureStats}``. The writer is always closed in a
    ``finally`` (T-02.15-01 liveness).
    """
    monitors = health_monitors or {}
    stats: dict[int, capture.CaptureStats] = {}
    # Pre-fetch scan ids in THIS thread: worker threads must never touch the shared
    # write connection (only the single writer thread + main thread may), and
    # capture_drive itself only ever calls writer.submit (thread-safe queue).
    scan_ids = {gd.drive_id: _scan_id_for(conn, gd.drive_id) for gd in drives}
    writer = CatalogWriter(conn, batch_rows=50, batch_seconds=0.1)
    writer.start()

    def _one(gd):
        stats[gd.drive_id] = capture.capture_drive(
            writer,
            drive_id=gd.drive_id,
            scan_id=scan_ids[gd.drive_id],
            root=os.fspath(gd.source_root),
            platform=platform,
            hash_fn=hash_fns[gd.drive_id],
            junk_rules=None,
            health_monitor=monitors.get(gd.drive_id),
        )

    try:
        with ThreadPoolExecutor(max_workers=len(drives)) as ex:
            list(ex.map(_one, drives))
    finally:
        writer.close()
    conn.commit()
    return stats


# ── NFR-13 scaling: ≥3 concurrent pipelines ≤1.3× the slowest solo drive ──────


@pytest.mark.benchmark
def test_three_pipeline_scaling_under_1_3x(multi_drive_catalog, tmp_catalog, fake_platform):
    drives = multi_drive_catalog.drives
    assert len(drives) >= 3, "NFR-13 requires ≥3 concurrent pipelines"

    # Distinct per-drive per-read delays so the slowest drive is unambiguous.
    delays = {drives[0].drive_id: 0.004, drives[1].drive_id: 0.008, drives[2].drive_id: 0.016}
    hash_fns = {did: _mk_sleep_hash(d) for did, d in delays.items()}
    slowest = drives[2]  # 0.016 s/read

    # Slowest drive's SOLO elapsed (one pipeline, one writer).
    t0 = time.perf_counter()
    _run_pipelines_through_one_writer(tmp_catalog, [slowest], hash_fns, fake_platform)
    slowest_solo = time.perf_counter() - t0

    # All three CONCURRENTLY through the same single-writer model.
    t0 = time.perf_counter()
    _run_pipelines_through_one_writer(tmp_catalog, list(drives[:3]), hash_fns, fake_platform)
    concurrent = time.perf_counter() - t0

    ratio = concurrent / slowest_solo
    assert concurrent <= 1.30 * slowest_solo, (
        f"NFR-13: 3-pipeline concurrent elapsed {concurrent:.3f}s exceeded 1.30× the "
        f"slowest solo {slowest_solo:.3f}s (ratio {ratio:.3f}); pipelines are not "
        f"overlapping through the single writer"
    )


# ── NFR-13 isolation: one slow/bad drive never stalls the others ──────────────


def test_slow_or_bad_drive_does_not_stall_others(multi_drive_catalog, tmp_catalog, fake_platform):
    drives = multi_drive_catalog.drives[:3]
    bad = drives[0]

    def _error_storm(abs_path: str, size: int, cutoff: int = 0) -> bytes:
        raise OSError(errno.EIO, "simulated failing drive")

    def _good(abs_path: str, size: int, cutoff: int = 0) -> bytes:
        return (hash(abs_path) & 0xFFFFFFFF).to_bytes(32, "big")

    hash_fns = {bad.drive_id: _error_storm}
    hash_fns.update({gd.drive_id: _good for gd in drives[1:]})
    # Each drive gets its OWN monitor — a trip must halt only that drive (§11.1).
    monitors = {
        gd.drive_id: health.HealthMonitor("flash", config_mod.Config().health_profiles)
        for gd in drives
    }

    stats = _run_pipelines_through_one_writer(
        tmp_catalog, drives, hash_fns, fake_platform, health_monitors=monitors
    )

    # The bad drive halted ITSELF on the error storm (per-drive health halt, D-12).
    assert stats[bad.drive_id].halted, "the erroring drive must halt itself (health monitor)"
    assert stats[bad.drive_id].errors >= 1

    # The other two pipelines completed EVERY row — they were never gated on the bad
    # drive (the NFR-13 no-stall property). The corpus writes 16 files/drive.
    for gd in drives[1:]:
        (n_hashed,) = tmp_catalog.execute(
            "SELECT COUNT(*) FROM files WHERE drive_id=? AND hash IS NOT NULL", (gd.drive_id,)
        ).fetchone()
        assert n_hashed == 16, f"fast drive {gd.slug} was stalled/incomplete: {n_hashed}/16"
        assert not stats[gd.drive_id].halted, f"fast drive {gd.slug} halted spuriously"


# ── §11.1 single-writer invariant: exactly ONE write connection served all ────


def test_single_writer_holds_under_concurrency(tmp_path, monkeypatch, fake_platform):
    from fixtures.multi_drive import generate_multi_drive

    # Count every db.connect (write-connection) call. The N-pipeline model must open
    # EXACTLY ONE — a regression to per-drive write connections (the SQLITE_BUSY storm,
    # T-02.15-01) would bump this and fail the build.
    real_connect = db.connect
    calls = {"n": 0}

    def _counting_connect(path):
        calls["n"] += 1
        return real_connect(path)

    monkeypatch.setattr(db, "connect", _counting_connect)

    catalog = tmp_path / "catalog.sqlite"
    conn = db.connect(os.fspath(catalog))  # the ONE and only write connection
    migrations.apply(conn)
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    gen = generate_multi_drive(conn, corpus, n_drives=3)
    conn.commit()

    assert calls["n"] == 1, "exactly one write connection must exist before the run"

    hash_fns = {
        gd.drive_id: (lambda p, s, c=0: (hash(p) & 0xFFFFFFFF).to_bytes(32, "big"))
        for gd in gen.drives
    }
    try:
        stats = _run_pipelines_through_one_writer(conn, gen.drives, hash_fns, fake_platform)

        # The single-writer invariant: capture_drive + CatalogWriter opened NO new
        # write connection — the count is still exactly one.
        assert calls["n"] == 1, (
            f"a second write connection was opened ({calls['n']} total) — the "
            f"single-CatalogWriter/§11.1 invariant was violated (SQLITE_BUSY storm risk)"
        )

        # All three drives' rows landed via that one shared writer.
        for gd in gen.drives:
            (n_hashed,) = conn.execute(
                "SELECT COUNT(*) FROM files WHERE drive_id=? AND hash IS NOT NULL",
                (gd.drive_id,),
            ).fetchone()
            assert n_hashed == 16, f"{gd.slug} lost rows through the shared writer: {n_hashed}/16"
            assert not stats[gd.drive_id].halted
    finally:
        conn.close()
