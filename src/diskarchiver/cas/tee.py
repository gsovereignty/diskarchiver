"""Bounded destination-write pool (§11.1 / NFR-13 / Q-28).

All concurrent ``capture``/``ingest`` pipelines share ONE :class:`TeePool` so
several drives writing at once do not thrash the destination. The pool is sized to
DESTINATION BANDWIDTH, not drive count (Q-28): a small ``max_workers`` bounds how
many objects are copied+verified into the CAS at once, and a bounded in-flight
limit applies backpressure to producers.

It mirrors :class:`~diskarchiver.catalog.writer.CatalogWriter`'s liveness contract:
``submit`` applies backpressure while the pool is healthy but NEVER blocks forever
— if a worker died (e.g. a destination ``SQLITE_FULL``/``IOError`` or an
``IntegrityError`` from the store), the next ``submit`` (and ``close``) raises the
captured error promptly rather than hanging (NFR-2 liveness).

The pool routes EVERY destination write through :func:`store.stage_object` — it
introduces no second write path and never opens a source for writing (NFR-1).

Note (02-12, do NOT implement here): the fused single-touch byte capture
(§11.2.4 — teeing the bytes already read for the hash instead of re-reading the
source) lives in the ``capture`` per-entry handler, which writes the CAS temp
during the hash read and then calls :func:`store.finalize_published_temp`. This
pool is the concurrency-bounding substrate the ``ingest`` pass submits into.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor

from diskarchiver.cas import store

#: Default worker count — small, sized to destination bandwidth (Q-28), NOT to the
#: number of attached drives.
DEFAULT_MAX_WORKERS = 2

#: How long a blocking slot-acquire waits before re-checking pool liveness. Small
#: enough that a dead pool is observed promptly; large enough to avoid busy-spin.
_ACQUIRE_POLL_SECONDS = 0.5


class TeePool:
    """A bounded pool that funnels destination writes through ``store.stage_object``."""

    def __init__(
        self,
        *,
        max_workers: int = DEFAULT_MAX_WORKERS,
        max_in_flight: int | None = None,
    ) -> None:
        if max_workers < 1:
            raise ValueError("max_workers must be >= 1")
        # In-flight (queued + running) bound; default to a small multiple of the
        # worker count so producers get backpressure rather than unbounded queuing.
        if max_in_flight is None:
            max_in_flight = max_workers * 2
        if max_in_flight < max_workers:
            raise ValueError("max_in_flight must be >= max_workers")
        self._executor = ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="cas-tee"
        )
        self._slots = threading.BoundedSemaphore(max_in_flight)
        self._lock = threading.Lock()
        self._error: BaseException | None = None
        self._closed = False

    def submit(
        self,
        src_path: str,
        staging_root: str,
        expected_hash: bytes,
        *,
        hash_fn: Callable[..., bytes] | None = None,
    ) -> None:
        """Schedule a ``store.stage_object`` publish, applying bounded backpressure.

        Raises the first captured worker error promptly if the pool has died
        (NFR-2 liveness) instead of blocking forever on a full in-flight bound.
        """
        self._raise_if_dead()
        # Backpressure: block for an in-flight slot, but re-check liveness each
        # poll so a dead pool is observed promptly rather than wedging the producer.
        while not self._slots.acquire(timeout=_ACQUIRE_POLL_SECONDS):
            self._raise_if_dead()

        def _task() -> store.StageResult:
            try:
                if hash_fn is not None:
                    return store.stage_object(
                        src_path, staging_root, expected_hash, hash_fn=hash_fn
                    )
                return store.stage_object(src_path, staging_root, expected_hash)
            finally:
                # Release the in-flight slot on BOTH success and failure so
                # backpressure tracks outstanding work exactly.
                self._slots.release()

        try:
            future = self._executor.submit(_task)
        except RuntimeError:
            # Executor already shut down: give the slot back and surface the state.
            self._slots.release()
            raise
        future.add_done_callback(self._on_done)

    def close(self) -> None:
        """Drain in-flight work and re-raise the first worker error (if any).

        ``shutdown(wait=True)`` blocks until every submitted publish has finished,
        so a straggler ``IntegrityError``/``IOError`` is captured before we re-raise.
        """
        self._closed = True
        self._executor.shutdown(wait=True)
        if self._error is not None:
            raise self._error

    # ── internals ────────────────────────────────────────────────────────────
    def _on_done(self, future: Future) -> None:
        exc = future.exception()
        if exc is not None:
            with self._lock:
                if self._error is None:
                    self._error = exc

    def _raise_if_dead(self) -> None:
        """Raise the first captured worker error, or refuse a closed pool."""
        if self._error is not None:
            raise self._error
        if self._closed:
            raise RuntimeError("TeePool is closed; cannot accept more work")
