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

    def start(self) -> None:
        self._thread.start()

    def submit(self, sql: str, rows: list[tuple]) -> None:
        """Enqueue a batch of parameterized rows for ``sql`` (blocks if full)."""
        self._queue.put((sql, rows))

    def close(self) -> None:
        """Signal stop, drain the queue with a final flush, and join the thread."""
        self._queue.put(_STOP)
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
        except BaseException as exc:  # surface to close()
            self._error = exc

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
