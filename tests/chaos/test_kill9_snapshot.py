"""kill -9 mid-snapshot: no torn destination file, last-good survives (NFR-5, NG5).

The catalog is the single unrecoverable artifact (SPEC §7.1 DD-1, §9 NFR-5): a torn
snapshot that overwrites the last-known-good destroys recoverability. This chaos
control proves that CANNOT happen. A known-good snapshot is published first, then a
second snapshot runs as a real subprocess with a SLOWED destination-copy step (a
chunked write with a sleep, mirroring the slowed hash in ``test_kill9_resume.py``)
so the kill window is wide and deterministic. The subprocess is ``kill -9``'d at a
randomized point once the destination temp is being written but BEFORE the atomic
rename completes.

Invariants proved (T-02-11-01/03):
  * the destination canonical ``catalog.sqlite`` still opens and returns "ok" from
    ``PRAGMA integrity_check`` — NO torn/partial canonical file is ever produced;
  * every published timestamped snapshot passes ``integrity_check``;
  * the previously published good snapshot is byte-intact (last-good never dropped
    or corrupted);
  * any leftover destination temp (uuid-suffixed ``.tmp``) is NOT the canonical file.

The subprocess touches no real hardware and never writes to a source path (NFR-1):
snapshot I/O is confined to a LOCAL temp beside the catalog and the destination dir.
"""

from __future__ import annotations

import os
import random
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

from diskarchiver import snapshot
from diskarchiver.catalog import db, migrations

pytestmark = pytest.mark.slow

N_FILES = 1000

# A standalone snapshot runner: slows the destination copy (chunked write + sleep)
# so the parent can reliably kill -9 mid-copy, before the atomic rename. Confined
# to the LOCAL temp + destination dir — no platform, no source writes.
_RUNNER = """\
import os
import sys
import time

from diskarchiver import snapshot

_real_open = open


def _slow_copyfile(src, dst, *args, **kwargs):
    with _real_open(src, "rb") as fh:
        data = fh.read()
    half = len(data) // 2
    with _real_open(dst, "wb") as out:
        out.write(data[:half])
        out.flush()
        os.fsync(out.fileno())
        time.sleep(1.0)          # wide, deterministic kill window (pre-rename)
        out.write(data[half:])
        out.flush()
        os.fsync(out.fileno())


snapshot.shutil.copyfile = _slow_copyfile

# No conn -> standalone runner degrades to no FR-R4 event (still publishes safely).
snapshot.snapshot_catalog(sys.argv[1], sys.argv[2])
"""


def _make_catalog(path: Path, *, n_files: int) -> None:
    conn = db.connect(os.fspath(path))
    migrations.apply(conn)
    conn.execute(
        "INSERT INTO devices (slug, physical_desc, created_at, updated_at) "
        "VALUES ('dev','d',datetime('now'),datetime('now'))"
    )
    conn.execute(
        "INSERT INTO drives (device_id, slug, media_kind, created_at, updated_at) "
        "VALUES (1,'drive','flash',datetime('now'),datetime('now'))"
    )
    conn.execute(
        "INSERT INTO scans (drive_id, started_at, status, tool_version) "
        "VALUES (1,datetime('now'),'complete','test')"
    )
    conn.executemany(
        "INSERT INTO files (drive_id, first_scan_id, scan_id, path, size, hash) "
        "VALUES (1,1,1,?,?,?)",
        [(f"file_{i:05d}.bin", 4096 + i, bytes([i % 256]) * 32) for i in range(n_files)],
    )
    conn.commit()
    conn.close()


def _integrity_ok(path: Path) -> bool:
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        row = conn.execute("PRAGMA integrity_check").fetchone()
        return bool(row) and row[0] == "ok"
    finally:
        conn.close()


def _published(dest: Path) -> list[Path]:
    return sorted(p for p in dest.glob("catalog.*.sqlite"))


def test_kill9_midsnapshot_never_torn_last_good_survives(tmp_path):
    catalog = tmp_path / "catalog.sqlite"
    dest = tmp_path / "dest"
    dest.mkdir()
    _make_catalog(catalog, n_files=N_FILES)

    # ── (1) publish ONE known-good snapshot in-process (fast path) ─────────────
    good = snapshot.snapshot_catalog(os.fspath(catalog), os.fspath(dest))
    good_published = Path(good["path"])
    good_published_bytes = good_published.read_bytes()
    canonical = dest / snapshot.CANONICAL_NAME
    good_canonical_bytes = canonical.read_bytes()
    assert _integrity_ok(canonical)

    runner = tmp_path / "snap_runner.py"
    runner.write_text(_RUNNER)

    # ── (2) launch a slowed snapshot; kill -9 while a dest temp is being written ─
    proc = subprocess.Popen(
        [sys.executable, os.fspath(runner), os.fspath(catalog), os.fspath(dest)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    killed_mid = False
    deadline = time.monotonic() + 20.0
    try:
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                break  # finished before we could catch a temp — retry below
            # A uuid-suffixed dest temp exists only mid-copy, before the rename.
            if list(dest.glob(".catalog.*.tmp")):
                time.sleep(random.uniform(0.0, 0.5))  # randomized kill point
                if proc.poll() is None:
                    os.kill(proc.pid, 9)
                    killed_mid = True
                break
            time.sleep(0.005)
    finally:
        proc.wait(timeout=20)

    assert killed_mid, "snapshot finished before it could be killed mid-copy"

    # ── (3) invariants: no torn canonical, last-good intact ────────────────────
    # The canonical pointer is byte-identical to the prior good copy — the kill
    # landed before any rename could replace it (never old-good -> partial).
    assert canonical.exists()
    assert canonical.read_bytes() == good_canonical_bytes
    assert _integrity_ok(canonical)

    # Every published timestamped snapshot opens and passes integrity_check — no
    # torn/partial *final* file was ever produced.
    published = _published(dest)
    assert good_published in published
    for snap in published:
        assert _integrity_ok(snap), f"torn published snapshot: {snap}"

    # The prior good published snapshot is byte-intact (last-known-good survived).
    assert good_published.read_bytes() == good_published_bytes

    # Any leftover destination temp is a stray uuid .tmp — never the canonical.
    for stray in dest.glob(".catalog.*.tmp"):
        assert stray.name != snapshot.CANONICAL_NAME
