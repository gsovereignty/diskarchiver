"""Catalog connection factory (SPEC §7.2, §11.1; RESEARCH Pattern 1).

Every write path uses a single connection created here and handed to the one
dedicated :class:`~diskarchiver.catalog.writer.CatalogWriter` thread; readers
use separate read-only connections (WAL readers never block the writer).
"""

from __future__ import annotations

import sqlite3

# PRAGMAs applied to every connection. journal_mode=WAL must be set outside a
# transaction, so we open in autocommit mode, apply PRAGMAs, then switch the
# connection to explicit-transaction control (autocommit=False) for the short
# WAL transactions the writer uses.
_WRITE_PRAGMAS = (
    "PRAGMA journal_mode=WAL",
    "PRAGMA synchronous=NORMAL",
    "PRAGMA busy_timeout=30000",
    "PRAGMA foreign_keys=ON",
)


def connect(path: str) -> sqlite3.Connection:
    """Open (or create) a read/write catalog connection with WAL PRAGMAs.

    ``check_same_thread=False`` is required because the connection is handed to
    the dedicated writer thread; the single-writer discipline (not thread
    affinity) is what serializes writes.
    """
    conn = sqlite3.connect(path, autocommit=True, check_same_thread=False)
    for pragma in _WRITE_PRAGMAS:
        conn.execute(pragma)
    # Switch to explicit-transaction control: autocommit=False so the writer's
    # batches are committed as discrete short WAL transactions.
    conn.autocommit = False
    return conn


def connect_readonly(path: str) -> sqlite3.Connection:
    """Open a read-only connection (WAL readers never block the writer)."""
    uri = f"file:{path}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, autocommit=True, check_same_thread=False)
    conn.execute("PRAGMA busy_timeout=30000")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn
