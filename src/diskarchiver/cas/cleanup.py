"""CAS cleanup: teed-then-skipped auto-clean (D2-13/FR-I2) + gated cleanup (FR-I3).

Both functions delete ONLY CAS bytes under ``staging_root`` (destination-only,
NFR-1) and record every state change + deletion as an :func:`events.emit`
dual-write inside the caller's transaction, then ``conn.commit()`` (FR-R4).

D2-13 reconciliation: broad teeing (D2-12) publishes bytes to the CAS before
Gate-1 approval, so an object whose FINAL disposition resolves to ``skip`` must be
reclaimed and NEVER counted as staged-keep. The staged-keep tally is therefore
derived from committed ``objects.state`` filtered by disposition (NOT an in-memory
tee counter), so it stays correct across a kill-9 resume (mirrors the committed-
truth tally at ``commands/scan.py``).

FR-I3: a CAS object may be removed for rejected-plan residue ONLY when it is
verified present in the archive (``objects.state='archived'``) OR covered by an
approved decision. Any un-gated deletion is refused.
"""

from __future__ import annotations

import os
import sqlite3

from diskarchiver import events
from diskarchiver.cas import store

# Keep-dominance (D2-02/D2-04): an object's disposition resolves to ``skip`` ONLY
# when it has an explicit skip disposition classification, has NO keep disposition
# classification, and is neither sensitive (FR-S11) nor a Time Machine member
# (FR-C10/S12) — the two mandatory file-level rescues force-keep it regardless.
_SKIP_DISPOSED_SQL = """
SELECT o.hash
FROM objects o
WHERE o.sensitive = 0
  AND NOT EXISTS (
    SELECT 1 FROM files f
    JOIN tree_instances t ON t.id = f.tree_instance_id
    WHERE f.hash = o.hash AND t.kind = 'backup:time-machine'
  )
  AND NOT EXISTS (
    SELECT 1 FROM classifications c
    WHERE c.hash = o.hash AND c.stage = 'disposition' AND c.category = 'keep'
  )
  AND EXISTS (
    SELECT 1 FROM classifications c
    WHERE c.hash = o.hash AND c.stage = 'disposition' AND c.category LIKE 'skip:%'
  )
"""

#: The staged-keep tally: objects physically staged whose disposition is NOT skip
#: (keep-dominance). Derived from committed truth, never an in-memory counter.
_STAGED_KEEP_TALLY_SQL = (
    "SELECT COUNT(*) FROM objects WHERE state = 'staged' "
    "AND hash NOT IN (" + _SKIP_DISPOSED_SQL + ")"
)


class CleanupRefused(Exception):
    """A gated CAS deletion was refused (FR-I3): the object is neither archived
    nor covered by an approved decision, so its bytes must not be removed."""


def staged_keep_tally(conn: sqlite3.Connection) -> int:
    """Count staged-keep objects from committed ``objects.state`` (D2-13/FR-I2).

    Teed-then-skipped objects are excluded because their disposition resolves to
    ``skip``; a resume recomputes the same count (no volatile counter).
    """
    (count,) = conn.execute(_STAGED_KEEP_TALLY_SQL).fetchone()
    return int(count)


def auto_clean_teed_then_skipped(conn: sqlite3.Connection, staging_root: str) -> int:
    """Reclaim CAS bytes for teed objects whose final disposition is skip (D2-13).

    For each skip-disposed object present in the CAS (or still marked ``staged``):
    unlink the CAS object (idempotent — a missing file is tolerated), flip
    ``objects.state`` back to ``pending`` (a skipped object is NEVER staged and
    NEVER counted as staged-keep, FR-I2), and emit a ``cas-autoclean`` event — all
    inside the writer transaction. Returns the number of objects reclaimed.
    """
    cleaned = 0
    skip_disposed = [row[0] for row in conn.execute(_SKIP_DISPOSED_SQL).fetchall()]
    for digest in skip_disposed:
        path = store.cas_object_path(staging_root, digest)
        present = store.is_staged(staging_root, digest)
        row = conn.execute("SELECT state FROM objects WHERE hash=?", (digest,)).fetchone()
        state = row[0] if row is not None else None
        # Only act on objects that were actually teed (present on disk) or are
        # still recorded staged; a never-teed skip needs no reclaim.
        if not present and state != "staged":
            continue
        if present:
            os.unlink(path)
        conn.execute(
            "UPDATE objects SET state='pending', staged_at=NULL WHERE hash=?",
            (digest,),
        )
        events.emit(conn, "cas-autoclean", digest.hex(), {"reason": "teed-then-skipped"})
        conn.commit()
        cleaned += 1
    return cleaned


def _has_approved_decision(conn: sqlite3.Connection, digest: bytes) -> bool:
    row = conn.execute(
        "SELECT 1 FROM classifications WHERE hash=? AND status='approved' LIMIT 1",
        (digest,),
    ).fetchone()
    return row is not None


def cleanup_rejected_residue(
    conn: sqlite3.Connection,
    staging_root: str,
    digest: bytes,
    *,
    approved_decision: bool = False,
) -> None:
    """Remove rejected-plan CAS residue, gated by FR-I3.

    Removes the CAS object ONLY IF it is verified present in the archive
    (``objects.state='archived'``) OR covered by an approved decision (an
    ``approved`` classifications row, or a caller-supplied ``approved_decision``).
    Otherwise raises :class:`CleanupRefused` and does NOT unlink — FR-I3 forbids
    any un-gated CAS deletion. On an approved deletion, unlinks the CAS bytes
    (idempotent) and emits a ``cas-cleanup`` event.
    """
    row = conn.execute("SELECT state FROM objects WHERE hash=?", (digest,)).fetchone()
    archived = row is not None and row[0] == "archived"
    approved = approved_decision or _has_approved_decision(conn, digest)
    if not (archived or approved):
        raise CleanupRefused(
            f"refusing to remove CAS object {digest.hex()}: neither archived nor "
            "covered by an approved decision (FR-I3)"
        )
    if store.is_staged(staging_root, digest):
        os.unlink(store.cas_object_path(staging_root, digest))
    events.emit(
        conn,
        "cas-cleanup",
        digest.hex(),
        {"gate": "archived" if archived else "approved"},
    )
    conn.commit()
