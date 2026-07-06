"""The single dedicated catalog writer thread (SPEC §11.1; RESEARCH Pattern 1).

SQLite permits exactly one writer globally even in WAL mode. Every producer
(N concurrent drive pipelines) funnels ``(sql, rows)`` batches through one
:class:`CatalogWriter`, which owns the sole write connection and commits in short
transactions at 500 rows OR 5 s, whichever comes first. No second write
connection is ever opened — the connection is passed in, never created here.
"""

from __future__ import annotations

import queue
import sqlite3
import threading
import time
from collections import defaultdict

# Sentinel enqueued by close() to drain and stop the thread.
_STOP = object()

DEFAULT_BATCH_ROWS = 500
DEFAULT_BATCH_SECONDS = 5.0
DEFAULT_QUEUE_MAXSIZE = 10_000

# How long a single blocking ``put`` waits before re-checking writer liveness.
# Small enough that a dead writer is observed promptly; large enough that a
# healthy writer applies real backpressure without busy-spinning.
_PUT_POLL_SECONDS = 0.5


class CatalogWriter:
    """A single writer thread draining a bounded queue of ``(sql, rows)`` batches."""

    def __init__(
        self,
        conn: sqlite3.Connection,
        batch_rows: int = DEFAULT_BATCH_ROWS,
        batch_seconds: float = DEFAULT_BATCH_SECONDS,
        queue_maxsize: int = DEFAULT_QUEUE_MAXSIZE,
    ) -> None:
        self._conn = conn
        self._batch_rows = batch_rows
        self._batch_seconds = batch_seconds
        self._queue: queue.Queue = queue.Queue(maxsize=queue_maxsize)
        self._thread = threading.Thread(
            target=self._run, name="catalog-writer", daemon=True
        )
        self._error: BaseException | None = None
        # Set on EVERY thread exit (clean or by error) so a producer can always
        # observe termination even if it is blocked on a full queue (NFR-2 liveness).
        self._dead = threading.Event()

    def start(self) -> None:
        self._thread.start()

    def submit(self, sql: str, rows: list[tuple]) -> None:
        """Enqueue a batch of parameterized rows for ``sql``.

        Applies backpressure while the writer is healthy, but NEVER blocks
        forever: if the writer thread has died (e.g. a destination
        ``SQLITE_FULL`` / ``SQLITE_IOERR`` during a multi-TB campaign) this
        raises the captured write error promptly instead of hanging on a full
        bounded queue (NFR-2 liveness).
        """
        self._raise_if_dead()
        item = (sql, rows)
        while True:
            try:
                self._queue.put(item, timeout=_PUT_POLL_SECONDS)
                return
            except queue.Full:
                # The queue is full — either the writer is merely slow (healthy
                # backpressure, retry) or it has died (raise the captured error
                # instead of looping forever).
                self._raise_if_dead()

    def _raise_if_dead(self) -> None:
        """Raise the captured write error (or a RuntimeError) if the writer is dead."""
        if self._error is not None:
            raise self._error
        if self._dead.is_set() or not self._thread.is_alive():
            raise self._error or RuntimeError(
                "catalog writer thread is not running; cannot accept more rows"
            )

    def close(self) -> None:
        """Signal stop, drain the queue with a final flush, and join the thread.

        If the writer thread is already dead, skip the ``_STOP`` enqueue (which
        would block forever on a full queue) and go straight to join + re-raise.
        """
        if self._thread.is_alive():
            # Only a live thread will ever consume the sentinel. Use a bounded
            # put loop so a thread that dies mid-close cannot wedge us on a full
            # queue (NFR-2 liveness).
            while self._thread.is_alive():
                try:
                    self._queue.put(_STOP, timeout=_PUT_POLL_SECONDS)
                    break
                except queue.Full:
                    if self._dead.is_set() or not self._thread.is_alive():
                        break
        self._thread.join()
        if self._error is not None:
            raise self._error

    # ── internals ────────────────────────────────────────────────────────────
    def _run(self) -> None:
        pending: dict[str, list[tuple]] = defaultdict(list)
        pending_count = 0
        deadline = time.monotonic() + self._batch_seconds
        try:
            while True:
                timeout = max(0.0, deadline - time.monotonic())
                try:
                    item = self._queue.get(timeout=timeout)
                except queue.Empty:
                    # Time-based flush window elapsed.
                    pending_count = self._flush(pending, pending_count)
                    deadline = time.monotonic() + self._batch_seconds
                    continue

                if item is _STOP:
                    self._flush(pending, pending_count)
                    return

                sql, rows = item
                pending[sql].extend(rows)
                pending_count += len(rows)
                if pending_count >= self._batch_rows:
                    pending_count = self._flush(pending, pending_count)
                    deadline = time.monotonic() + self._batch_seconds
        except BaseException as exc:  # surface to close() / submit()
            self._error = exc
        finally:
            # Set on every exit (error OR clean _STOP return) so a producer
            # blocked on a full queue always observes termination (NFR-2).
            self._dead.set()

    def _flush(self, pending: dict[str, list[tuple]], pending_count: int) -> int:
        if pending_count == 0:
            return 0
        # One short transaction per flush (the commit batch is the checkpoint).
        for sql, rows in pending.items():
            if rows:
                self._conn.executemany(sql, rows)
        self._conn.commit()
        pending.clear()
        return 0
