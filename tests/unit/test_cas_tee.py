"""Unit tests for the bounded destination-write pool (§11.1 / NFR-13 / NFR-2).

Proves: all submits publish and close cleanly; in-flight concurrency is bounded to
the worker count (backpressure, not unbounded queuing); a dead worker surfaces
promptly on submit or close (liveness — no hang); and no source is ever opened for
writing.
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import blake3
import pytest

from diskarchiver.cas import store, tee


def _digest(content: bytes) -> bytes:
    return blake3.blake3(content).digest()


def _staging(cas_dest: Path) -> str:
    return os.fspath(cas_dest / "staging")


def test_all_submits_publish_and_close_returns_cleanly(cas_dest):
    staging_root = _staging(cas_dest)
    pool = tee.TeePool(max_workers=3)
    digests = []
    for i in range(12):
        content = f"tee payload {i}\n".encode() * 64
        digest = _digest(content)
        src = cas_dest / f"src-{i}.bin"
        src.write_bytes(content)
        digests.append(digest)
        pool.submit(os.fspath(src), staging_root, digest)

    pool.close()

    for digest in digests:
        assert store.is_staged(staging_root, digest)


def test_in_flight_concurrency_is_bounded(cas_dest):
    staging_root = _staging(cas_dest)
    max_workers = 2
    pool = tee.TeePool(max_workers=max_workers, max_in_flight=max_workers)

    live = 0
    peak = 0
    lock = threading.Lock()

    def slow_hash(path, size):  # noqa: ARG001 — fault-injection seam, slowed
        nonlocal live, peak
        with lock:
            live += 1
            peak = max(peak, live)
        try:
            time.sleep(0.05)
            return _digest(Path(path).read_bytes())
        finally:
            with lock:
                live -= 1

    for i in range(10):
        content = f"bounded {i}\n".encode() * 32
        digest = _digest(content)
        src = cas_dest / f"src-{i}.bin"
        src.write_bytes(content)
        pool.submit(os.fspath(src), staging_root, digest, hash_fn=slow_hash)

    pool.close()
    assert peak <= max_workers, f"peak concurrency {peak} exceeded bound {max_workers}"


def test_dead_worker_surfaces_promptly_no_hang(cas_dest):
    staging_root = _staging(cas_dest)
    pool = tee.TeePool(max_workers=2)

    def corrupting(path, size):  # noqa: ARG001 — force an IntegrityError in a worker
        return b"\x00" * 32

    content = b"will fail integrity\n" * 16
    digest = _digest(content)
    src = cas_dest / "bad.bin"
    src.write_bytes(content)
    pool.submit(os.fspath(src), staging_root, digest, hash_fn=corrupting)

    # The IntegrityError surfaces on a later submit OR on close — never a hang.
    deadline = time.monotonic() + 10.0
    surfaced = False
    while time.monotonic() < deadline:
        try:
            other = b"healthy\n" * 8
            other_digest = _digest(other)
            other_src = cas_dest / "ok.bin"
            other_src.write_bytes(other)
            pool.submit(os.fspath(other_src), staging_root, other_digest)
        except store.IntegrityError:
            surfaced = True
            break
        time.sleep(0.02)

    if not surfaced:
        with pytest.raises(store.IntegrityError):
            pool.close()
    else:
        # close must also re-raise the captured error rather than swallow it.
        with pytest.raises(store.IntegrityError):
            pool.close()


def test_pool_never_writes_to_source(cas_dest):
    staging_root = _staging(cas_dest)
    pool = tee.TeePool(max_workers=2)
    content = b"immutable source bytes\n" * 100
    digest = _digest(content)
    src = cas_dest / "src.bin"
    src.write_bytes(content)
    before = os.stat(src)

    pool.submit(os.fspath(src), staging_root, digest)
    pool.close()

    after = os.stat(src)
    assert (before.st_ino, before.st_mtime_ns, before.st_size) == (
        after.st_ino,
        after.st_mtime_ns,
        after.st_size,
    )
    assert Path(src).read_bytes() == content
