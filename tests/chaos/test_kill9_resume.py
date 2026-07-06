"""kill -9 mid-scan resume (FR-S3 / NFR-2), the highest-risk chaos control.

A scan is launched as a real subprocess against a synthetic tree spanning many
commit batches, ``kill -9``'d at a randomized mid-scan point (once at least one
batch has committed but before the walk finishes), then relaunched. Because the
committed batch IS the checkpoint (D-13/D-14) and the killed generation is left
``running``, the relaunch auto-resumes that SAME generation (no ``--rescan``
flag, no new ``scans`` row) and skips the already-finished paths.

The invariants proved (T-06-02):
  * the final ``files`` row count equals the fixture file count with ZERO
    duplicate ``(drive_id, path)`` rows — idempotent ``ON CONFLICT`` (Pitfall 2);
  * every stored ``hash`` matches an independent BLAKE3-256 recompute;
  * the resume continues the interrupted generation rather than opening a fresh
    one (a single ``scans`` row reaching ``complete``), so at most one uncommitted
    batch of work is redone.

The subprocess uses a *slowed* hash (real BLAKE3 + a tiny per-file sleep) so the
kill window is wide and deterministic; the stored digests are still real.
"""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import blake3
import pytest

from diskarchiver.cli import main

pytestmark = pytest.mark.slow

N_FILES = 120

# A standalone scan runner: slows the hash (real digest + a small sleep) so the
# parent can reliably kill mid-scan, and injects a hermetic fake platform (no
# diskutil/caffeinate) so the subprocess never touches real hardware.
_RUNNER = """\
import contextlib
import sys
import time
import types

import diskarchiver.platform as platform_pkg
from diskarchiver.scan import hasher as _h
from diskarchiver.commands import scan as _scan

_real = _h.hash_file


def _slow(path, size, cutoff=_h.DEFAULT_MULTITHREAD_CUTOFF_BYTES):
    time.sleep(0.01)
    return _real(path, size, cutoff)


_h.hash_file = _slow

_fake = types.SimpleNamespace(
    read_birthtime=lambda p: None,
    inhibit_sleep=lambda: contextlib.nullcontext(),
)
platform_pkg.get_platform = lambda: _fake

_scan.run(sys.argv[1], sys.argv[2])
"""


def _independent_digest(path: str) -> bytes:
    h = blake3.blake3()
    with open(path, "rb") as fh:
        h.update(fh.read())
    return h.digest()


def _query(catalog: Path, sql: str, params=()):
    conn = sqlite3.connect(f"file:{catalog}?mode=ro", uri=True)
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def _count(catalog: Path, drive_id: int) -> int:
    return _query(catalog, "SELECT count(*) FROM files WHERE drive_id=?", (drive_id,))[0][0]


def _install_fake_platform(monkeypatch, fake_platform) -> None:
    monkeypatch.setattr(
        "diskarchiver.platform.get_platform", lambda: fake_platform, raising=False
    )


def test_kill9_midscan_resumes_without_rework_or_dupes(
    tmp_path, cli_runner, fake_platform, monkeypatch
):
    # ── build a fixture tree spanning many commit batches ──────────────────────
    src = tmp_path / "src"
    src.mkdir()
    for i in range(N_FILES):
        (src / f"file_{i:04d}.bin").write_bytes(f"chaos-content-{i}\n".encode() * 40)

    catalog = tmp_path / "catalog.sqlite"
    config = tmp_path / "diskarchiver.toml"
    # Small batches so commits (checkpoints) happen frequently mid-scan.
    config.write_text(
        f'catalog_path = "{catalog}"\n\n[pipeline]\nbatch_rows = 10\nbatch_seconds = 0.05\n'
    )

    # register + attach in-process with the fake platform (writes catalog + binding).
    _install_fake_platform(monkeypatch, fake_platform)
    cfg = ["--config", os.fspath(config)]
    assert cli_runner.invoke(
        main, [*cfg, "register", os.fspath(src), "chaos usb", "--slug", "chaos"]
    ).exit_code == 0
    assert cli_runner.invoke(
        main, [*cfg, "attach", os.fspath(src), "--confirm", "chaos"]
    ).exit_code == 0

    (drive_id,) = _query(catalog, "SELECT id FROM drives WHERE slug='chaos'")[0]

    runner = tmp_path / "scan_runner.py"
    runner.write_text(_RUNNER)

    # ── launch the scan and kill -9 it once a batch has committed mid-scan ──────
    proc = subprocess.Popen(
        [sys.executable, os.fspath(runner), os.fspath(config), "chaos"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    killed_mid = False
    deadline = time.monotonic() + 20.0
    try:
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                break  # exited before we could kill — handled below
            done = _count(catalog, drive_id)
            if 1 <= done < N_FILES:
                os.kill(proc.pid, 9)
                killed_mid = True
                break
            time.sleep(0.005)
    finally:
        proc.wait(timeout=20)

    assert killed_mid, "scan finished before it could be killed mid-stream"
    partial = _count(catalog, drive_id)
    assert partial < N_FILES  # the kill really interrupted an unfinished scan

    # ── relaunch: auto-resume the interrupted generation (D-14) ────────────────
    proc2 = subprocess.Popen(
        [sys.executable, os.fspath(runner), os.fspath(config), "chaos"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    assert proc2.wait(timeout=60) == 0

    # ── invariants ─────────────────────────────────────────────────────────────
    # (a) every file present exactly once — no duplicate (drive_id, path) rows.
    assert _count(catalog, drive_id) == N_FILES
    (dupes,) = _query(
        catalog,
        "SELECT count(*) FROM (SELECT drive_id, path FROM files "
        "GROUP BY drive_id, path HAVING count(*) > 1)",
    )[0]
    assert dupes == 0

    # (b) every stored hash matches an independent BLAKE3 recompute.
    rows = _query(catalog, "SELECT path, hash FROM files WHERE drive_id=?", (drive_id,))
    assert len(rows) == N_FILES
    for path, stored in rows:
        assert stored is not None, f"{path} left unhashed after resume"
        assert stored == _independent_digest(os.fspath(src / path))

    # (c) resume CONTINUED the interrupted generation (single scans row → complete),
    #     so at most one uncommitted batch was redone (no fresh generation).
    scans = _query(catalog, "SELECT status FROM scans WHERE drive_id=?", (drive_id,))
    assert len(scans) == 1
    assert scans[0][0] == "complete"
