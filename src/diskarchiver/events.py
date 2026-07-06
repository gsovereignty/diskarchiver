"""Audit-trail events (FR-R2/FR-R4, SPEC §10 events table).

FR-R2 demands that *every* mutating operation be reconstructible: a gap — an op
that changed state but was not logged — is a repudiation risk (T-07-01). ``emit``
therefore performs a **dual write** inside the caller's open transaction:

1. it inserts one ``events`` row (``at``, ``actor``, ``kind``, ``subject``,
   ``detail`` JSON), and
2. it appends one structured JSONL line to a log sink living *alongside the
   catalog* (D-16).

The JSONL line is appended **before** the caller commits, so a JSONL write
failure raises and aborts the whole op (the uncommitted ``events`` row rolls
back) — the tool never records a state change it could not also log. Neither half
can be committed without the other having been written, so the ``events`` row
count and the JSONL line count stay equal (completeness — no audit-trail gap).

The sink is derived from the catalog connection's own database file (``PRAGMA
database_list``) as ``<catalog-stem>.events.jsonl``; an in-memory catalog (no
backing file, tests only) degrades to the events-table half alone. The append
uses ``Path.open("a")`` — a method-style open that never writes to a *source*
drive (it writes only the destination-side audit log, NFR-1).
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

DEFAULT_ACTOR = "diskarchiver"

#: Suffix of the JSONL audit sink placed alongside the catalog (D-16).
JSONL_SUFFIX = ".events.jsonl"


def utc_now() -> str:
    """Current time as an ISO-8601 UTC string (``YYYY-MM-DDTHH:MM:SSZ``, §10.1)."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def jsonl_path(conn: sqlite3.Connection) -> Path | None:
    """Return the JSONL sink path alongside the catalog file, or None (in-memory).

    Resolves the connection's ``main`` database file via ``PRAGMA database_list``
    so the sink always sits next to whatever catalog the caller opened (D-16); an
    in-memory / anonymous database reports an empty file and yields ``None``.
    """
    for _seq, name, file in conn.execute("PRAGMA database_list").fetchall():
        if name == "main" and file:
            db_path = Path(file)
            return db_path.with_name(db_path.stem + JSONL_SUFFIX)
    return None


def emit(
    conn: sqlite3.Connection,
    kind: str,
    subject: str,
    detail: dict[str, Any] | None = None,
    actor: str = DEFAULT_ACTOR,
) -> None:
    """Dual-write one audit event inside the caller's open transaction (FR-R2).

    Inserts the ``events`` row AND appends the matching JSONL line before the
    caller commits, so the two halves are atomic with the mutating op: a JSONL
    write failure propagates and aborts the op (the uncommitted row rolls back),
    and neither half is ever committed without the other. Does not commit — the
    caller commits so the event is atomic with its mutating operation.
    """
    at = utc_now()
    detail_json = json.dumps(detail) if detail is not None else None
    conn.execute(
        "INSERT INTO events (at, actor, kind, subject, detail) VALUES (?,?,?,?,?)",
        (at, actor, kind, subject, detail_json),
    )
    _append_jsonl(conn, at=at, actor=actor, kind=kind, subject=subject, detail=detail)


def _append_jsonl(
    conn: sqlite3.Connection,
    *,
    at: str,
    actor: str,
    kind: str,
    subject: str,
    detail: dict[str, Any] | None,
) -> None:
    """Append one JSONL audit line to the sink beside the catalog (best sink resolve).

    Raises on any write failure so the caller's op aborts before commit — a
    logging failure must fail the mutation (FR-R2, no silent gap).
    """
    path = jsonl_path(conn)
    if path is None:  # in-memory catalog (tests): events-table half only.
        return
    line = json.dumps(
        {"at": at, "actor": actor, "kind": kind, "subject": subject, "detail": detail},
        sort_keys=True,
    )
    with path.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")
        fh.flush()
