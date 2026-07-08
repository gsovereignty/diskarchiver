"""Forward-only schema migrations keyed on ``PRAGMA user_version`` (SPEC §10.4).

The tool embeds an ordered, forward-only migration list. On open it applies any
pending migrations; opening a catalog *newer* than the tool understands is a hard
refusal (upgrade the tool, never downgrade the data).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

_SCHEMA_SQL = Path(__file__).with_name("schema.sql")
_SCHEMA_M1_SQL = Path(__file__).with_name("schema_m1.sql")
_SCHEMA_DIR_DECISIONS_SQL = Path(__file__).with_name("schema_dir_decisions.sql")
_SCHEMA_SCAN_EXCLUDE_SQL = Path(__file__).with_name("schema_scan_exclude.sql")

# Ordered forward-only migrations. Each entry is (target_version, callable(conn)).
# Migration 1 = the M0 baseline schema.
# Migration 2 = the M1 extension: deferred §10 tables/indexes/views (R-OQ2 extend,
#   never migrate — CREATE ... IF NOT EXISTS only, no ALTER/rebuild, no rows).
# Migration 3 = the dir_decisions Gate-1 verdict ledger (02-10, D2-18); same
#   extend-only discipline — CREATE ... IF NOT EXISTS only, no ALTER/rebuild, no rows.
# Migration 4 = the scan path-exclusion column files.excluded_reason (forward-only
#   ALTER; schema.sql stays frozen so a fresh DB never double-adds the column, G1).


def _migration_001_baseline(conn: sqlite3.Connection) -> None:
    conn.executescript(_SCHEMA_SQL.read_text(encoding="utf-8"))


def _migration_002_m1_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(_SCHEMA_M1_SQL.read_text(encoding="utf-8"))


def _migration_003_dir_decisions(conn: sqlite3.Connection) -> None:
    conn.executescript(_SCHEMA_DIR_DECISIONS_SQL.read_text(encoding="utf-8"))


def _migration_004_scan_exclude(conn: sqlite3.Connection) -> None:
    conn.executescript(_SCHEMA_SCAN_EXCLUDE_SQL.read_text(encoding="utf-8"))


_MIGRATIONS: list[tuple[int, object]] = [
    (1, _migration_001_baseline),
    (2, _migration_002_m1_tables),
    (3, _migration_003_dir_decisions),
    (4, _migration_004_scan_exclude),
]

#: The highest schema version this build of the tool understands.
SCHEMA_VERSION = max(v for v, _ in _MIGRATIONS)


class CatalogTooNewError(RuntimeError):
    """Raised when the catalog's user_version exceeds what this tool supports."""


def _user_version(conn: sqlite3.Connection) -> int:
    (version,) = conn.execute("PRAGMA user_version").fetchone()
    return int(version)


def apply(conn: sqlite3.Connection) -> int:
    """Apply pending migrations; return the resulting schema version.

    Refuses (raises :class:`CatalogTooNewError`) if the catalog is newer than the
    tool. Each migration runs in its own transaction and bumps ``user_version``.
    """
    current = _user_version(conn)
    if current > SCHEMA_VERSION:
        raise CatalogTooNewError(
            f"catalog schema version {current} is newer than this tool "
            f"(supports {SCHEMA_VERSION}); upgrade diskarchiver."
        )
    for target, migrate in _MIGRATIONS:
        if current < target:
            migrate(conn)  # type: ignore[operator]
            conn.execute(f"PRAGMA user_version={target}")
            conn.commit()
            current = target
    return current
