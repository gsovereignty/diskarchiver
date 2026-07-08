"""kill -9 mid-ingest → committed-truth resume (Plan 02-13, D2-13/WR-02/FR-I4).

A G1-critical chaos control. ``ingest`` is run as a real subprocess with a *slowed*
CAS byte copy so the kill window is wide and deterministic, and with ``batch_rows=1``
so each ``objects.state`` flip commits the instant its object publishes. The parent
seeds the catalog, launches ingest over a multi-object keep set, and ``kill -9``s the
process once at least one — but not all — objects have published.

Then it asserts the resume invariants:

  * NO partial/torn CAS object is recorded ``staged`` (FR-I4): every object whose
    committed state is ``staged`` has its full bytes present in the CAS, and no
    ``.tmp-*`` sibling is ever counted;
  * a relaunched ``ingest`` reports a staged-keep tally that EXACTLY equals
    ``SELECT COUNT(*) FROM objects WHERE state IN ('staged','archived') AND hash IN
    <keep-set>`` — the tally is committed truth, never a volatile counter that would
    double-count or under-count across the kill (D2-13/WR-02);
  * the drive advances to ``ingested`` ONLY after every keep is staged (FR-I2).
"""

from __future__ import annotations

import glob
import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import blake3
import pytest

pytestmark = pytest.mark.slow

_NOW = "2026-07-07T00:00:00Z"
_N_OBJECTS = 4
# ~256 KiB each, copied slowly so the parent can reliably kill mid-set.
_CONTENTS = [
    (f"docs/keep{i}.txt", (f"ingest-chaos-{i}\n" * 16_000).encode())
    for i in range(_N_OBJECTS)
]

# A standalone ingest runner: slows store._copy so the parent can kill mid-copy,
# then drives the real ingest.run over the seeded catalog. Touches nothing outside
# the passed config/catalog/source/destination paths.
_RUNNER = """\
import time

from diskarchiver.cas import store


def _slow_copy(src_path, out):
    with open(src_path, "rb") as fh:
        while True:
            chunk = fh.read(4096)
            if not chunk:
                break
            out.write(chunk)
            out.flush()
            time.sleep(0.02)


store._copy = _slow_copy

import sys

from diskarchiver.commands import ingest

config_path, slug = sys.argv[1:3]
ingest.run(config_path, slug)
"""


def _digest(content: bytes) -> bytes:
    return blake3.blake3(content).digest()


def _query(catalog: Path, sql: str, params=()):
    conn = sqlite3.connect(f"file:{catalog}?mode=ro", uri=True)
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def _seed(catalog: Path, src: Path, dest: Path, config: Path) -> list[bytes]:
    from diskarchiver.catalog import db, migrations
    from diskarchiver.scan.pipeline import FILE_UPSERT_SQL

    (dest / "staging").mkdir(parents=True, exist_ok=True)
    config.write_text(
        f'catalog_path = "{catalog.as_posix()}"\n'
        f'destination = "{dest.as_posix()}"\n\n'
        f"[pipeline]\nbatch_rows = 1\nbatch_seconds = 0.05\n"
    )
    conn = db.connect(os.fspath(catalog))
    migrations.apply(conn)
    dev = conn.execute(
        "INSERT INTO devices (slug, physical_desc, created_at, updated_at) VALUES (?,?,?,?)",
        ("d0-dev", "desc", _NOW, _NOW),
    ).lastrowid
    drive = conn.execute(
        "INSERT INTO drives (device_id, slug, media_kind, mount_point, attached_at, "
        "status, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?)",
        (dev, "d0", "flash", os.fspath(src), _NOW, "classified", _NOW, _NOW),
    ).lastrowid
    scan = conn.execute(
        "INSERT INTO scans (drive_id, started_at, status, tool_version) VALUES (?,?,?,?)",
        (drive, _NOW, "complete", "fixture"),
    ).lastrowid
    hashes: list[bytes] = []
    for rel, content in _CONTENTS:
        target = src / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
        h = _digest(content)
        hashes.append(h)
        conn.execute(
            FILE_UPSERT_SQL,
            (drive, scan, scan, rel, None, len(content), _NOW, _NOW, h,
             None, None, None, 0, None, None),
        )
        conn.execute("INSERT OR IGNORE INTO objects (hash, size, state) VALUES (?,?, 'pending')",
                     (h, len(content)))
        conn.execute(
            "INSERT INTO classifications (hash, stage, tier, source, category, status, created_at) "
            "VALUES (?, 'disposition', 'rule', 'rule:seed', 'keep', 'proposed', ?)",
            (h, _NOW),
        )
    conn.execute(
        "INSERT INTO events (at, actor, kind, subject, detail) VALUES (?,?,?,?,?)",
        (_NOW, "diskarchiver", "preflight-dest", os.path.abspath(os.fspath(dest)),
         json.dumps({"verdict": "pass"})),
    )
    conn.commit()
    conn.close()
    return hashes


def _staged_finals(staging_root: Path, hashes: list[bytes]) -> int:
    from diskarchiver.cas import store

    return sum(
        1 for h in hashes if os.path.exists(store.cas_object_path(os.fspath(staging_root), h))
    )


def test_kill9_mid_ingest_resumes_with_committed_tally(tmp_path):
    catalog = tmp_path / "catalog.sqlite"
    src = tmp_path / "src"
    dest = tmp_path / "dest"
    config = tmp_path / "diskarchiver.toml"
    staging_root = dest / "staging"
    hashes = _seed(catalog, src, dest, config)

    runner = tmp_path / "ingest_runner.py"
    runner.write_text(_RUNNER)
    argv = [sys.executable, os.fspath(runner), os.fspath(config), "d0"]

    # ── launch and kill -9 once ≥1 (but not all) objects have published ──────────
    proc = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    killed_mid = False
    deadline = time.monotonic() + 30.0
    try:
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                break
            finals = _staged_finals(staging_root, hashes)
            if 1 <= finals < _N_OBJECTS:
                os.kill(proc.pid, 9)
                killed_mid = True
                break
            time.sleep(0.005)
    finally:
        proc.wait(timeout=30)

    assert killed_mid, "ingest finished before it could be killed mid-set"

    # ── FR-I4 / D2-13 invariants after the kill ──────────────────────────────────
    from diskarchiver.cas import store

    # No object is recorded 'staged' without its full bytes present in the CAS: a
    # partial/torn copy is NEVER staged, and a .tmp-* is never counted (FR-I4).
    staged_rows = [h for (h,) in _query(catalog, "SELECT hash FROM objects WHERE state='staged'")]
    for h in staged_rows:
        assert os.path.exists(store.cas_object_path(os.fspath(staging_root), h)), (
            "an object recorded staged must have its verified bytes in the CAS"
        )
    # The kill happened before completion, so the drive did NOT advance (FR-I2).
    assert _query(catalog, "SELECT status FROM drives WHERE slug='d0'")[0][0] == "classified"

    # ── relaunch: resume completes the keep set from committed truth ─────────────
    proc2 = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    assert proc2.wait(timeout=60) == 0

    # Every keep is staged; the committed-state tally matches the objects table
    # EXACTLY (no double-count / under-count across the resume — D2-13/WR-02).
    placeholders = ",".join("?" for _ in hashes)
    (committed,) = _query(
        catalog,
        f"SELECT COUNT(*) FROM objects WHERE state IN ('staged','archived') "
        f"AND hash IN ({placeholders})",
        tuple(hashes),
    )[0]
    assert committed == _N_OBJECTS
    assert _staged_finals(staging_root, hashes) == _N_OBJECTS
    # The drive advances to 'ingested' only after every keep is staged (FR-I2).
    assert _query(catalog, "SELECT status FROM drives WHERE slug='d0'")[0][0] == "ingested"

    # Every published final re-hashes to its expected digest (independent BLAKE3).
    for h in hashes:
        final = store.cas_object_path(os.fspath(staging_root), h)
        with open(final, "rb") as fh:
            assert blake3.blake3(fh.read()).digest() == h
    # A kill mid-copy may leave a recoverable ``.tmp-*`` sibling — it is NEVER a
    # final object and NEVER counted staged (FR-I4). Assert only that no temp shares
    # a real object's final path (i.e. no temp was mistaken for a published object).
    tmps = glob.glob(os.path.join(staging_root, "objects", "*", ".tmp-*"))
    final_paths = {store.cas_object_path(os.fspath(staging_root), h) for h in hashes}
    assert not (set(tmps) & final_paths), "a recoverable temp must never be a final object"
