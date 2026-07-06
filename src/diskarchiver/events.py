"""Audit-trail events (FR-R2/FR-R4, SPEC §10 events table).

``emit`` inserts one row into the caller's transaction (it does NOT commit) so
the event is atomic with the mutating operation that produced it. The JSONL sink
half of FR-R2 is added in Plan 01-07.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from typing import Any

DEFAULT_ACTOR = "diskarchiver"


def utc_now() -> str:
    """Current time as an ISO-8601 UTC string (``YYYY-MM-DDTHH:MM:SSZ``, §10.1)."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def emit(
    conn: sqlite3.Connection,
    kind: str,
    subject: str,
    detail: dict[str, Any] | None = None,
    actor: str = DEFAULT_ACTOR,
) -> None:
    """Insert one ``events`` row inside the caller's open transaction.

    Does not commit — the caller commits so the event is atomic with its
    mutating operation.
    """
    conn.execute(
        "INSERT INTO events (at, actor, kind, subject, detail) VALUES (?,?,?,?,?)",
        (utc_now(), actor, kind, subject, json.dumps(detail) if detail is not None else None),
    )
