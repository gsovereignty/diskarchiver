"""Crash-safe catalog snapshot (FR-I6, NFR-5, D2-21, RESEARCH Q-31 / Pattern 5).

The catalog is the single unrecoverable artifact mid-project (NG5, SPEC §7.1 DD-1,
§9 NFR-5): a torn or corrupt snapshot that overwrites the last-known-good one
destroys recoverability. This module builds a snapshot pipeline that CANNOT do that.

Pipeline (Q-31 Pattern 5):

1. ``sqlite3.Connection.backup()`` from a **dedicated read connection**
   (:func:`diskarchiver.catalog.db.connect_readonly`, WAL readers never block the
   writer) into a **LOCAL** temp file beside the catalog — NEVER the destination FS
   (G-15). Batched (``pages=1000, sleep=0.05``) so it stays restart-tolerant and
   does not contend the single §11.1 writer. If the hot writer starves ``backup()``
   at scale it raises ``sqlite3.OperationalError`` and we fall back to
   ``VACUUM INTO`` (smaller artifact, longer read-lock — RESEARCH A2).
2. **Verify BEFORE publish:** open the local temp and assert ``PRAGMA
   integrity_check`` == ``"ok"`` plus a representative ``SELECT count(*) FROM files``.
   Any failure raises :class:`SnapshotError` and unlinks the local temp — the
   destination canonical file is never touched (block-on-HIGH, T-02-11-01).
3. **Atomic publish:** ``shutil.copyfile`` into a uuid-suffixed destination temp,
   ``os.fsync`` it, then ``os.replace`` (same-FS atomic, FR-I4) to a timestamped
   published name and refresh the stable ``catalog.sqlite`` pointer with a second
   atomic rename. The canonical file is only ever old-good or new-good, never partial.
4. **Rotation (publish-then-prune, never-drop-last-good):** only AFTER the new copy
   is durably renamed, prune published snapshots beyond ``keep`` — and the most
   recent (last-known-good) is NEVER a prune candidate (D2-21, NFR-5).
5. **Audit:** when a live ``conn`` is supplied, ``events.emit`` a ``snapshot``
   lifecycle record (FR-R4 dual-write) committed atomically with the operation;
   the standalone runner (no conn) degrades to no event without failing.
"""

from __future__ import annotations

import contextlib
import glob
import os
import shutil
import sqlite3
import tempfile
import uuid
from datetime import UTC, datetime

from . import events
from .catalog import db

#: Default number of timestamped published snapshots to retain (D2-21 rotation).
DEFAULT_KEEP = 7

#: Stable pointer to the newest published snapshot on the destination.
CANONICAL_NAME = "catalog.sqlite"

#: Glob for the timestamped published snapshots (excludes the bare canonical name,
#: which has no middle segment and so never matches ``catalog.*.sqlite``).
_PUBLISHED_GLOB = "catalog.*.sqlite"

#: Batched Online-Backup tuning: copy 1000 pages then yield for ``sleep`` seconds so
#: the backup stays restart-tolerant and does not starve the single writer (A2).
_BACKUP_PAGES = 1000
_BACKUP_SLEEP = 0.05


class SnapshotError(Exception):
    """A snapshot could not be produced or verified.

    Raised when the local backup fails ``PRAGMA integrity_check`` (block-on-HIGH,
    T-02-11-01) — the destination canonical file is never touched, so the prior
    last-known-good copy stays intact.
    """


def _utc_stamp() -> str:
    """Filesystem-safe, chronologically sortable UTC stamp with microsecond resolution."""
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%S_%fZ")


def _build_local_snapshot(source: sqlite3.Connection, local_tmp: str, use_vacuum: bool) -> str:
    """Fill ``local_tmp`` with a consistent copy of ``source``; return the method used.

    Primary path is the Online Backup API from the dedicated read connection; on
    ``sqlite3.OperationalError`` (the §11.1 hot writer starving the backup at scale)
    or when ``use_vacuum`` is forced, fall back to ``VACUUM INTO`` (RESEARCH A2).
    """
    if use_vacuum:
        return _vacuum_into(source, local_tmp)
    try:
        bkp = sqlite3.connect(local_tmp)
        try:
            source.backup(bkp, pages=_BACKUP_PAGES, sleep=_BACKUP_SLEEP)
        finally:
            bkp.close()
        return "backup"
    except sqlite3.OperationalError:
        # The hot writer starved backup(); fall back to the pre-vetted VACUUM INTO.
        return _vacuum_into(source, local_tmp)


def _vacuum_into(source: sqlite3.Connection, local_tmp: str) -> str:
    """``VACUUM INTO`` fallback — requires the target path not to exist first."""
    if os.path.exists(local_tmp):
        os.unlink(local_tmp)
    source.execute("VACUUM INTO ?", (local_tmp,))
    return "vacuum"


def _verify_snapshot(local_tmp: str) -> None:
    """Assert the local temp passes ``integrity_check`` + a representative query.

    Raises :class:`SnapshotError` on any failure so the caller aborts BEFORE any
    destination write (T-02-11-01). Runs on the LOCAL temp only — nothing crosses
    to the destination until this returns cleanly.
    """
    verifier = sqlite3.connect(f"file:{local_tmp}?mode=ro", uri=True)
    try:
        row = verifier.execute("PRAGMA integrity_check").fetchone()
        if row is None or row[0] != "ok":
            detail = row[0] if row else "no result"
            raise SnapshotError(f"snapshot failed integrity_check: {detail}")
        # Representative query — proves the schema/content is queryable, not just
        # structurally intact (Pattern 5).
        verifier.execute("SELECT count(*) FROM files").fetchone()
    except sqlite3.DatabaseError as exc:
        raise SnapshotError(f"snapshot is not a valid catalog: {exc}") from exc
    finally:
        verifier.close()


def _copy_to_dest_tmp(local_tmp: str, dest_dir: str) -> str:
    """Copy the verified local snapshot to a uuid-suffixed destination temp + fsync.

    Cleans up its own partial temp on any failure so a mid-copy crash/raise leaves
    a stray temp behind at worst — never a partial canonical file (T-02-11-03).
    """
    dest_tmp = os.path.join(dest_dir, f".catalog.{uuid.uuid4().hex}.tmp")
    try:
        shutil.copyfile(local_tmp, dest_tmp)
        fd = os.open(dest_tmp, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(dest_tmp)
        raise
    return dest_tmp


def _publish(local_tmp: str, dest_dir: str) -> str:
    """Atomically publish ``local_tmp`` to a timestamped name + refresh the pointer.

    Both writes go through a uuid temp + ``os.fsync`` + ``os.replace`` (same-FS
    atomic, FR-I4), so the canonical file is only ever old-good or new-good. Any
    dest temp still pending on failure is discarded — never left as a canonical.
    """
    published = _unique_published_path(dest_dir)
    canonical = os.path.join(dest_dir, CANONICAL_NAME)
    pending: list[str] = []
    try:
        t1 = _copy_to_dest_tmp(local_tmp, dest_dir)
        pending.append(t1)
        os.replace(t1, published)  # new verified copy durably in place FIRST
        pending.remove(t1)

        t2 = _copy_to_dest_tmp(local_tmp, dest_dir)
        pending.append(t2)
        os.replace(t2, canonical)  # refresh the stable pointer
        pending.remove(t2)
    finally:
        for stray in pending:
            with contextlib.suppress(OSError):
                os.unlink(stray)
    return published


def _unique_published_path(dest_dir: str) -> str:
    """A not-yet-existing ``catalog.<stamp>.sqlite`` path on the destination."""
    while True:
        candidate = os.path.join(dest_dir, f"catalog.{_utc_stamp()}.sqlite")
        if not os.path.exists(candidate):
            return candidate


def _rotate(dest_dir: str, keep: int) -> list[str]:
    """Prune published snapshots beyond ``keep``; NEVER drop the last-known-good.

    Runs strictly AFTER the new copy is durably published. The newest snapshot is
    never a prune candidate even if ``keep`` math would select it (never-drop-last-
    good, D2-21/NFR-5); ``keep`` is floored at 1 for the same reason.
    """
    published = sorted(glob.glob(os.path.join(dest_dir, _PUBLISHED_GLOB)), reverse=True)
    effective_keep = max(int(keep), 1)
    for old in published[effective_keep:]:
        with contextlib.suppress(OSError):
            os.unlink(old)
    return published[:effective_keep]


def snapshot_catalog(
    catalog_path: str,
    dest_dir: str,
    *,
    keep: int = DEFAULT_KEEP,
    trigger: str = "manual",
    conn: sqlite3.Connection | None = None,
    use_vacuum: bool = False,
) -> dict[str, object]:
    """Publish a crash-safe, verified snapshot of the live-WAL catalog to ``dest_dir``.

    Returns a dict describing the publish: ``path`` (timestamped published file),
    ``method`` (``"backup"`` | ``"vacuum"``), and ``kept`` (retained snapshot paths).

    The SQLite machinery runs entirely on LOCAL storage beside ``catalog_path``
    (G-15); only the finished, integrity-verified file crosses to ``dest_dir``. On a
    failed integrity check the destination is never touched and the prior good copy
    stays intact (T-02-11-01). When ``conn`` is supplied, an FR-R4 ``snapshot`` event
    is dual-written and committed atomically with the publish; without it the
    snapshot still succeeds (standalone runner degrades to no event).
    """
    local_dir = os.path.dirname(os.path.abspath(catalog_path)) or "."
    fd, local_tmp = tempfile.mkstemp(dir=local_dir, suffix=".snap.tmp")
    os.close(fd)

    source = db.connect_readonly(catalog_path)
    try:
        method = _build_local_snapshot(source, local_tmp, use_vacuum)
        _verify_snapshot(local_tmp)  # BEFORE any destination write (block-on-HIGH)
        published = _publish(local_tmp, dest_dir)
        kept = _rotate(dest_dir, keep)  # publish-then-prune, never-drop-last-good
    finally:
        source.close()
        with contextlib.suppress(OSError):
            os.unlink(local_tmp)

    if conn is not None:
        stem = os.path.splitext(os.path.basename(catalog_path))[0]
        events.emit(
            conn,
            "snapshot",
            stem,
            {"trigger": trigger, "path": published, "kept": keep, "method": method},
        )
        conn.commit()

    return {"path": published, "method": method, "kept": kept}
