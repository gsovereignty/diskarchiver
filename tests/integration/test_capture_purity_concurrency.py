"""D2-11 scan-purity + §11.1/NFR-13 concurrent-capture correctness invariants.

Two guards:

1. **scan purity** — running the M0 ``scan`` pipeline writes ONLY ``files`` rows:
   zero objects under the destination ``staging/objects`` tree, zero ``objects`` /
   ``classifications`` rows, and the M0 files-row contract (hash/mime/kind/flags)
   intact. ``scan_drive`` is byte-for-byte unchanged (it is not in this plan's
   ``files_modified``); this proves capture's CAS/disposition wiring never leaked
   into it.

2. **concurrent capture** — ≥3 ``capture_drive`` pipelines over distinct drives
   share the ONE ``CatalogWriter`` and ONE bounded destination-write budget and
   run concurrently. All rows funnel through the single write connection, every
   drive's rows are complete, one artificially-slow drive does NOT stall the
   others, and nothing deadlocks (the single-writer/bounded-pool liveness holds).
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

from diskarchiver import config as config_mod
from diskarchiver.cas import store as cas_store
from diskarchiver.catalog.writer import CatalogWriter
from diskarchiver.scan import capture, hasher, pipeline

_NOW = "2026-07-07T00:00:00Z"


def _seed_drive(conn, slug: str) -> tuple[int, int]:
    device_id = conn.execute(
        "INSERT INTO devices (slug, physical_desc, created_at, updated_at) VALUES (?,?,?,?)",
        (slug, f"{slug} usb", _NOW, _NOW),
    ).lastrowid
    drive_id = conn.execute(
        "INSERT INTO drives (device_id, slug, media_kind, created_at, updated_at) "
        "VALUES (?,?,?,?,?)",
        (device_id, f"{slug}-a", "flash", _NOW, _NOW),
    ).lastrowid
    scan_id = conn.execute(
        "INSERT INTO scans (drive_id, started_at, status, tool_version) VALUES (?,?,?,?)",
        (drive_id, _NOW, "running", "0.2.0"),
    ).lastrowid
    conn.commit()
    return drive_id, scan_id


# ── 1. scan purity (D2-11) ────────────────────────────────────────────────────


def test_scan_writes_no_cas_objects_or_disposition_rows(tmp_path, tmp_catalog, fake_platform):
    src = tmp_path / "src"
    (src / "docs").mkdir(parents=True)
    (src / "a.txt").write_bytes(b"alpha content\n")
    (src / "docs" / "b.md").write_bytes(b"# header\nbody\n")
    staging = tmp_path / "dest" / "staging"
    (staging / "objects").mkdir(parents=True)
    drive_id, scan_id = _seed_drive(tmp_catalog, "pure")

    writer = CatalogWriter(tmp_catalog, batch_rows=4, batch_seconds=0.05)
    writer.start()
    try:
        stats = pipeline.scan_drive(
            writer,
            drive_id=drive_id,
            scan_id=scan_id,
            root=os.fspath(src),
            platform=fake_platform,
        )
    finally:
        writer.close()

    assert stats.files_seen >= 2
    # No CAS objects were written under the destination staging tree.
    assert list((staging / "objects").rglob("*")) == []
    # scan wrote ZERO objects / classifications rows (capture territory).
    assert tmp_catalog.execute("SELECT COUNT(*) FROM objects").fetchone()[0] == 0
    assert tmp_catalog.execute("SELECT COUNT(*) FROM classifications").fetchone()[0] == 0
    # The M0 files-row contract still holds: every readable file has a hash.
    rows = tmp_catalog.execute(
        "SELECT path, hash FROM files WHERE drive_id=? AND error IS NULL", (drive_id,)
    ).fetchall()
    assert rows
    assert all(h is not None for _p, h in rows)


# ── 2. concurrent capture (§11.1 / NFR-13 correctness) ────────────────────────


def _build_drive_tree(tmp_path: Path, name: str, n_files: int) -> Path:
    root = tmp_path / name
    root.mkdir()
    for i in range(n_files):
        # Distinct content per (drive, file) → distinct hashes → each drive stages
        # its own objects (no cross-drive dedup masking a lost row).
        (root / f"{name}_{i}.dat").write_bytes(f"{name} unique payload {i}\n".encode() * 50)
    return root


def test_concurrent_captures_share_one_writer_without_stall_or_deadlock(
    tmp_path, tmp_catalog, fake_platform
):
    staging_root = os.fspath(tmp_path / "dest" / "staging")
    os.makedirs(os.path.join(staging_root, "objects"), exist_ok=True)

    junk_rules = config_mod.load_rule_pack("junk").sections

    drives = []
    for name in ("alpha", "bravo", "charlie"):
        root = _build_drive_tree(tmp_path, name, 4)
        drive_id, scan_id = _seed_drive(tmp_catalog, name)
        drives.append((name, root, drive_id, scan_id))

    # ONE writer + ONE bounded destination-write budget shared by all pipelines.
    writer = CatalogWriter(tmp_catalog, batch_rows=3, batch_seconds=0.05)
    writer.start()
    publish_slots = threading.BoundedSemaphore(2)

    # 'charlie' is artificially slow: its fused read sleeps, but must not stall the
    # other two pipelines (independent threads).
    def slow_tee(abs_path, size, sroot, cutoff, header_n):
        time.sleep(0.25)
        return cas_store.hash_and_tee_temp(abs_path, size, sroot, cutoff, header_n)

    durations: dict[str, float] = {}
    errors: dict[str, BaseException] = {}

    def _run(name, root, drive_id, scan_id):
        t0 = time.monotonic()
        try:
            capture.capture_drive(
                writer,
                drive_id=drive_id,
                scan_id=scan_id,
                root=os.fspath(root),
                platform=fake_platform,
                cas_store=cas_store,
                staging_root=staging_root,
                junk_rules=junk_rules,
                publish_slots=publish_slots,
                tee_hash_fn=slow_tee if name == "charlie" else None,
            )
        except BaseException as exc:  # noqa: BLE001 — captured for the assertion
            errors[name] = exc
        finally:
            durations[name] = time.monotonic() - t0

    threads = [threading.Thread(target=_run, args=d) for d in drives]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)  # a deadlock/hang would trip this
    try:
        assert all(not t.is_alive() for t in threads), "a capture pipeline hung (deadlock)"
        assert not errors, f"capture raised: {errors}"
    finally:
        writer.close()

    # Every drive's rows are complete and funneled through the ONE write connection.
    for name, _root, drive_id, _scan_id in drives:
        (n_files,) = tmp_catalog.execute(
            "SELECT COUNT(*) FROM files WHERE drive_id=? AND hash IS NOT NULL", (drive_id,)
        ).fetchone()
        assert n_files == 4, f"{name} lost rows: {n_files}"
        # Each drive's unique objects were staged in the shared CAS.
        (staged,) = tmp_catalog.execute(
            "SELECT COUNT(DISTINCT o.hash) FROM objects o "
            "JOIN files f ON f.hash=o.hash "
            "WHERE f.drive_id=? AND o.state='staged'",
            (drive_id,),
        ).fetchone()
        assert staged == 4, f"{name} staged {staged}/4"

    # The slow drive did not stall the others: the two fast drives finished well
    # before charlie's ~1s of injected sleep (4 files × 0.25s).
    assert durations["alpha"] < durations["charlie"]
    assert durations["bravo"] < durations["charlie"]
    assert durations["charlie"] >= 1.0

    # Committed truth agrees across all three drives (total staged objects == 12).
    (total_staged,) = tmp_catalog.execute(
        "SELECT COUNT(*) FROM objects WHERE state='staged'"
    ).fetchone()
    assert total_staged == 12
    # The CAS holds exactly those 12 published objects (no partial/temp residue).
    published = list(Path(staging_root, "objects").rglob("*"))
    files_only = [p for p in published if p.is_file()]
    assert len(files_only) == 12
    assert not any(p.name.startswith(".tmp-capture-") for p in files_only)


def test_hasher_and_fused_digests_agree():
    """The fused single-read digest equals hasher.hash_file (finalize re-hash gate)."""
    import tempfile

    with tempfile.TemporaryDirectory() as d:
        src = Path(d) / "x.bin"
        src.write_bytes(b"consistency across update paths\n" * 1000)
        staging = Path(d) / "staging"
        (staging / "objects").mkdir(parents=True)
        size = src.stat().st_size
        fused, _hdr, tmp = cas_store.hash_and_tee_temp(os.fspath(src), size, os.fspath(staging))
        plain = hasher.hash_file(os.fspath(src), size)
        assert fused == plain
        os.unlink(tmp)
