"""kill -9 mid-CAS-write invariant (FR-I4 / D2-15), a G1-critical chaos control.

A ``stage_object`` publish is run as a real subprocess with a *slowed* byte copy
so the kill window is wide and deterministic. The parent inserts nothing itself:
the runner opens a real catalog, inserts the ``objects`` row as ``pending``, calls
the slowed ``stage_object``, and records ``state='staged'`` ONLY after the publish
returns. The parent ``kill -9``s the moment a ``.tmp-*`` sibling appears (copy in
flight, before ``os.replace``), then asserts the FR-I4 invariants:

  * the final ``<b3-hex>`` object does NOT exist (no partial-final);
  * at most one recoverable ``.tmp-*`` sibling remains;
  * the ``objects`` row is still ``pending`` (a partial is NEVER recorded staged).

A relaunch then completes cleanly: the object publishes, its stored state is
``staged``, and an independent BLAKE3 recompute of the published bytes equals the
expected digest.
"""

from __future__ import annotations

import glob
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import blake3
import pytest

pytestmark = pytest.mark.slow

# ~256 KiB copied in 4 KiB chunks with a 20 ms per-chunk sleep ⇒ a ~1.3 s window.
_CONTENT = b"chaos-cas-write-payload\n" * 10_000

# A standalone stage runner: slows store._copy (real bytes + a small per-chunk
# sleep) so the parent can reliably kill mid-copy, records staged ONLY on a clean
# publish return, and touches nothing outside the passed catalog/staging paths.
_RUNNER = """\
import os
import sys
import time

from diskarchiver.catalog import db, migrations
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

catalog_path, staging_root, src_path, expected_hex = sys.argv[1:5]
expected = bytes.fromhex(expected_hex)

conn = db.connect(catalog_path)
migrations.apply(conn)
conn.execute(
    "INSERT OR IGNORE INTO objects(hash, size, state) VALUES (?,?, 'pending')",
    (expected, os.path.getsize(src_path)),
)
conn.commit()

store.stage_object(src_path, staging_root, expected)

# record 'staged' STRICTLY after a successful publish (FR-I4)
conn.execute(
    "UPDATE objects SET state='staged', staged_at=? WHERE hash=?",
    ("2026-07-07T00:00:00Z", expected),
)
conn.commit()
conn.close()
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


def _state(catalog: Path, digest: bytes) -> str | None:
    rows = _query(catalog, "SELECT state FROM objects WHERE hash=?", (digest,))
    return rows[0][0] if rows else None


def test_kill9_midwrite_leaves_recoverable_temp_never_staged(tmp_path):
    catalog = tmp_path / "catalog.sqlite"
    staging_root = tmp_path / "dest" / "staging"
    staging_root.mkdir(parents=True)
    src = tmp_path / "src.bin"
    src.write_bytes(_CONTENT)
    expected = blake3.blake3(_CONTENT).digest()
    final_dir = staging_root / "objects" / expected.hex()[:2]

    runner = tmp_path / "stage_runner.py"
    runner.write_text(_RUNNER)

    argv = [
        sys.executable,
        os.fspath(runner),
        os.fspath(catalog),
        os.fspath(staging_root),
        os.fspath(src),
        expected.hex(),
    ]

    # ── launch and kill -9 the moment the copy temp appears (mid-write) ──────────
    proc = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    killed_mid = False
    deadline = time.monotonic() + 20.0
    try:
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                break
            tmps = glob.glob(os.path.join(final_dir, ".tmp-*")) if final_dir.exists() else []
            final_present = (final_dir / expected.hex()).exists()
            if tmps and not final_present:
                os.kill(proc.pid, 9)
                killed_mid = True
                break
            time.sleep(0.005)
    finally:
        proc.wait(timeout=20)

    assert killed_mid, "stage finished before it could be killed mid-write"

    # ── FR-I4 invariants after the kill ──────────────────────────────────────────
    final = final_dir / expected.hex()
    assert not final.exists(), "a partial-final object must never exist"
    tmps = glob.glob(os.path.join(final_dir, ".tmp-*")) if final_dir.exists() else []
    assert len(tmps) <= 1, "at most one recoverable temp may remain"
    assert _state(catalog, expected) == "pending", "a partial must never be recorded staged"

    # ── relaunch: publish cleanly and record staged ─────────────────────────────
    proc2 = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    assert proc2.wait(timeout=60) == 0

    assert final.exists(), "relaunch must publish the object"
    assert _state(catalog, expected) == "staged"
    assert _independent_digest(os.fspath(final)) == expected
