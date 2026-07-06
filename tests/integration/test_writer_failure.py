"""Destination-write-failure liveness + completeness regression (GAP #2, NFR-2).

When the single catalog writer thread dies because the destination catalog write
fails (a realistic ``SQLITE_FULL`` / ``SQLITE_IOERR`` during a multi-TB campaign),
the tool must FAIL FAST and VISIBLY, never silently:

  (a) a subsequent ``submit()`` raises PROMPTLY (bounded time) instead of blocking
      forever once the bounded queue fills — proving there is no indefinite hang
      (mirrors the verifier's 3 s repro);
  (b) the captured write error is surfaced (re-raised), not swallowed;
  (c) rows committed BEFORE the failure remain queryable in the catalog — the
      committed batch is a valid checkpoint and is never silently discarded.

The failure is forced deterministically (no real disk-full needed) by submitting a
batch whose SQL targets a nonexistent table, so the writer's ``executemany`` raises
``sqlite3.OperationalError`` on flush and the thread dies.
"""

from __future__ import annotations

import sqlite3
import threading
import time

from diskarchiver.catalog.writer import CatalogWriter

# Bounded wall-clock budget for "did not hang" — matches the verifier's 3 s repro.
HANG_TIMEOUT_SECONDS = 3.0


def _read_conn(writer_conn: sqlite3.Connection) -> sqlite3.Connection:
    """Open an INDEPENDENT read connection to the same catalog file (WAL reader)."""
    db_path = writer_conn.execute("PRAGMA database_list").fetchall()[0][2]
    return sqlite3.connect(db_path)


def test_forced_flush_error_makes_submit_raise_promptly_and_preserves_committed(
    tmp_catalog,
):
    conn = tmp_catalog
    # Resolve the catalog file path BEFORE the writer thread takes over the conn.
    db_path = conn.execute("PRAGMA database_list").fetchall()[0][2]
    conn.execute("CREATE TABLE scratch (x INTEGER)")
    conn.commit()

    # batch_rows=1 flushes+commits on every submit; a small bounded queue makes the
    # "queue fills after the writer dies" hang reproducible if the guard were absent.
    writer = CatalogWriter(conn, batch_rows=1, batch_seconds=0.05, queue_maxsize=2)
    writer.start()

    # 1) A GOOD batch commits first — this is the checkpoint that must survive.
    writer.submit("INSERT INTO scratch (x) VALUES (?)", [(1,), (2,), (3,)])

    # Wait (bounded) until the good batch is committed and visible to a WAL reader.
    ro = sqlite3.connect(db_path)
    deadline = time.monotonic() + HANG_TIMEOUT_SECONDS
    committed = 0
    while time.monotonic() < deadline:
        (committed,) = ro.execute("SELECT count(*) FROM scratch").fetchone()
        if committed == 3:
            break
        time.sleep(0.02)
    assert committed == 3, "good batch was never committed before forcing the failure"

    # 2) Force a flush-time write failure: this batch targets a nonexistent table, so
    #    the writer's executemany raises sqlite3.OperationalError on flush and the
    #    thread dies. Then keep submitting — a healthy writer would just apply
    #    backpressure, but a DEAD writer must make submit() raise within a bounded time.
    result: dict[str, BaseException] = {}

    def keep_submitting() -> None:
        try:
            for _ in range(10_000):
                writer.submit("INSERT INTO no_such_table (x) VALUES (?)", [(9,)])
                time.sleep(0.005)
        except BaseException as exc:  # noqa: BLE001 - capture whatever escaped
            result["error"] = exc

    worker = threading.Thread(target=keep_submitting, name="producer")
    worker.start()
    worker.join(timeout=HANG_TIMEOUT_SECONDS)

    # (a) No indefinite hang: the producer terminated within the bounded budget.
    assert not worker.is_alive(), (
        "submit() blocked forever after the writer thread died (NFR-2 liveness regression)"
    )
    # (b) The captured write failure was surfaced, not swallowed.
    assert "error" in result, "submit() returned without raising after writer death"
    assert isinstance(result["error"], sqlite3.OperationalError)

    # (c) The rows committed BEFORE the failure are still present — not silently dropped.
    (still_there,) = ro.execute("SELECT count(*) FROM scratch").fetchone()
    ro.close()
    assert still_there == 3


def test_close_does_not_hang_on_a_dead_writer(tmp_catalog):
    """close() must join + re-raise the captured error without blocking on a full queue."""
    conn = tmp_catalog
    conn.execute("CREATE TABLE scratch (x INTEGER)")
    conn.commit()

    writer = CatalogWriter(conn, batch_rows=1, batch_seconds=0.05, queue_maxsize=2)
    writer.start()
    # Kill the writer with a bad flush.
    writer.submit("INSERT INTO no_such_table (x) VALUES (?)", [(1,)])

    # Wait (bounded) for the thread to actually die.
    deadline = time.monotonic() + HANG_TIMEOUT_SECONDS
    while writer._thread.is_alive() and time.monotonic() < deadline:  # noqa: SLF001
        time.sleep(0.02)

    closed: dict[str, BaseException] = {}

    def do_close() -> None:
        try:
            writer.close()
        except BaseException as exc:  # noqa: BLE001
            closed["error"] = exc

    t = threading.Thread(target=do_close, name="closer")
    t.start()
    t.join(timeout=HANG_TIMEOUT_SECONDS)

    assert not t.is_alive(), "close() blocked on a dead writer (NFR-2 liveness regression)"
    # close() re-raises the captured write error rather than hiding it.
    assert isinstance(closed.get("error"), sqlite3.OperationalError)
