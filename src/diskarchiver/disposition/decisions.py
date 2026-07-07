"""Gate-1 directory-decision ledger + cascade resolver (D2-18, §8.6.1, FR-C9).

This is the G1-critical human-decision surface. Each verdict at a directory node
(``approve-skip`` / ``reject-keep`` / ``defer``) is recorded in ``dir_decisions``
and cascades to that node's subtree; a more-specific (longer-prefix) child verdict
overrides its parent (most-specific-path-wins, D2-18). Approved skips are then
materialized into ``classifications`` as ``approved`` disposition rows — exactly
the surface ``v_unaccounted`` cites when a drive is retired (FR-V3, §8.6.1).

Two absolute overrides (D2-04) hold no matter what a directory verdict says:
sensitive objects (``objects.sensitive=1``, FR-S11) and Time Machine members
(``tree_instances.kind='backup:time-machine'``, FR-C10) are NEVER assigned an
approved skip. Missing a skip only ever keeps more — the G1-safe direction.

Purity: :func:`resolve_verdict` is a pure function over injected rows (no DB), so
the cascade/child-override logic is unit-testable in isolation, mirroring the
pure-classifier style of ``scan/signals.py`` and ``disposition/rules.py``. All SQL
in the DB-touching helpers is parameterized (ASVS V5 / T-02-10-05) — drive_id,
dir, hash and reason are never string-interpolated.
"""

from __future__ import annotations

import sqlite3

from diskarchiver import events
from diskarchiver.disposition import rules


def _components(path: str) -> list[str]:
    """Split a POSIX-normalized directory path into its non-empty components."""
    return [p for p in path.replace("\\", "/").split("/") if p]


def _is_prefix(decision_dir: str, file_dir: str) -> bool:
    """True iff ``decision_dir`` is a COMPONENT prefix of (or equal to) ``file_dir``.

    Compared on path components, never raw strings, so ``Backup/Doc`` is NOT a
    prefix of ``Backup/Documents``. The drive root ('' → no components) is a prefix
    of every directory (it governs the whole drive).
    """
    d = _components(decision_dir)
    f = _components(file_dir)
    if len(d) > len(f):
        return False
    return f[: len(d)] == d


def _parent(path: str) -> str:
    """Return the drive-relative parent directory of a file path (POSIX-normalized)."""
    norm = path.replace("\\", "/")
    parent, _, _name = norm.rpartition("/")
    return parent


def resolve_verdict(decisions, file_dir: str) -> str | None:
    """Most-specific-path-wins verdict for ``file_dir`` (D2-18), or ``None``.

    ``decisions`` is any iterable of ``(dir, verdict)`` pairs (e.g. active
    ``dir_decisions`` rows for a drive). Returns the verdict of the row whose
    ``dir`` is the LONGEST component-prefix of ``file_dir`` — so a more-specific
    child decision overrides its parent's cascade. Returns ``None`` when no row is
    a prefix (→ default keep, D2-03).
    """
    best_len = -1
    best_verdict: str | None = None
    for dir_, verdict in decisions:
        if _is_prefix(dir_, file_dir):
            dlen = len(_components(dir_))
            if dlen > best_len:
                best_len = dlen
                best_verdict = verdict
    return best_verdict


def _governing(decisions_full, file_dir: str):
    """Return the most-specific governing decision row for ``file_dir``, or ``None``.

    ``decisions_full`` is an iterable of ``(dir, verdict, reason, decision_group)``
    tuples; the returned row carries the reason/group used to annotate a
    materialized skip.
    """
    best_len = -1
    best = None
    for row in decisions_full:
        if _is_prefix(row[0], file_dir):
            dlen = len(_components(row[0]))
            if dlen > best_len:
                best_len = dlen
                best = row
    return best


def record_decision(
    conn: sqlite3.Connection,
    drive_id: int,
    dir: str,
    verdict: str,
    reason: str | None,
    source: str,
    decision_group: str | None,
) -> None:
    """Record one Gate-1 directory verdict, superseding any prior active row.

    Supersedes (``status='superseded'``) any existing ``approved`` row for the
    same ``(drive_id, dir)`` then inserts the new ``approved`` verdict, so a
    re-decide leaves exactly one active row per node (idempotent decision surface).
    Does NOT commit — the caller commits so the verdict is atomic with its FR-R4
    event (§8.6.1, DD-7).
    """
    conn.execute(
        "UPDATE dir_decisions SET status='superseded' "
        "WHERE drive_id=? AND dir=? AND status='approved'",
        (drive_id, dir),
    )
    conn.execute(
        "INSERT INTO dir_decisions "
        "(drive_id, dir, verdict, reason, source, decision_group, status, created_at) "
        "VALUES (?,?,?,?,?,?, 'approved', ?)",
        (drive_id, dir, verdict, reason, source, decision_group, events.utc_now()),
    )


_MANUAL_SUPERSEDE_SQL = (
    "UPDATE classifications SET status='superseded' "
    "WHERE hash=? AND stage='disposition' AND tier='manual' AND status='approved'"
)

_MANUAL_UPSERT_SQL = (
    "INSERT INTO classifications "
    "(hash, stage, tier, source, category, confidence, input_digest, status, created_at) "
    "VALUES (?, 'disposition', 'manual', ?, ?, NULL, NULL, 'approved', ?) "
    "ON CONFLICT(hash, stage, tier, source) DO UPDATE SET "
    "category=excluded.category, status='approved', created_at=excluded.created_at"
)


def materialize_skips(conn: sqlite3.Connection, drive_id: int) -> tuple[int, int]:
    """Reconcile approved-skip ``classifications`` for objects sighted on ``drive_id``.

    Resolves every object sighted on the drive under the CURRENT active
    ``dir_decisions`` set by keep-dominance (D2-02): an object is skip only if
    EVERY one of its sightings resolves to ``approve-skip`` (most-specific-path-wins
    per sighting, D2-18) and it is neither sensitive nor a Time Machine member
    (D2-04 absolute override); any ``reject-keep`` / ``defer`` / undecided sighting
    keeps the object. Sightings on OTHER drives without a decision resolve to keep,
    so a globally-shared object is never skipped from under a drive that still keeps
    it (G1-safe).

    For each skip-resolved object it upserts an ``approved`` ``skip:<reason>`` row
    (``stage='disposition'``, ``tier='manual'``, ``source=decision_group``); for
    each object that is NOT (any longer) skip it supersedes any prior approved
    manual skip row (the reject/defer child-override path). Prior manual rows are
    superseded first so re-deciding never accretes a second active row.

    Does NOT commit — the caller commits so the transition is atomic with its
    FR-R4 event. Returns ``(objects_skipped, bytes_skipped)``.
    """
    decisions_by_drive: dict[int, list] = {}
    for drv, dir_, verdict, reason, group in conn.execute(
        "SELECT drive_id, dir, verdict, reason, decision_group FROM dir_decisions "
        "WHERE status='approved'"
    ).fetchall():
        decisions_by_drive.setdefault(drv, []).append((dir_, verdict, reason, group))

    target_hashes = [
        row[0]
        for row in conn.execute(
            "SELECT DISTINCT hash FROM files "
            "WHERE drive_id=? AND hash IS NOT NULL AND missing_since_scan_id IS NULL",
            (drive_id,),
        ).fetchall()
    ]

    created_at = events.utc_now()
    objects_skipped = 0
    bytes_skipped = 0

    for h in target_hashes:
        sightings = conn.execute(
            "SELECT f.drive_id, f.path, f.size, o.sensitive, ti.kind "
            "FROM files f "
            "JOIN objects o ON o.hash = f.hash "
            "LEFT JOIN tree_instances ti ON ti.id = f.tree_instance_id "
            "WHERE f.hash=? AND f.missing_since_scan_id IS NULL",
            (h,),
        ).fetchall()

        all_skip = True
        reasons: set[str] = set()
        group_for_reason: dict[str, str | None] = {}
        size = 0
        for drv, path, sz, sensitive, kind in sightings:
            size = sz
            if sensitive == 1 or kind == "backup:time-machine":
                all_skip = False  # D2-04 absolute override — never skip these.
                break
            gov = _governing(decisions_by_drive.get(drv, []), _parent(path))
            if gov is not None and gov[1] == "approve-skip":
                if gov[2] is not None:  # governing reason annotation
                    reasons.add(gov[2])
                    group_for_reason[gov[2]] = gov[3]
            else:
                all_skip = False  # reject-keep / defer / undecided → keep-dominant
                break

        # Supersede any prior approved manual skip row regardless of the new verdict,
        # so a reject/defer that now keeps the object drops it out of v_unaccounted's
        # approved-skip branch (§8.6.1 cross-tier: newest verdict wins).
        conn.execute(_MANUAL_SUPERSEDE_SQL, (h,))

        if all_skip and reasons:
            reason = rules.reason_precedence(reasons)
            source = group_for_reason.get(reason) or "manual"
            conn.execute(_MANUAL_UPSERT_SQL, (h, source, rules.skip(reason), created_at))
            objects_skipped += 1
            bytes_skipped += size

    return objects_skipped, bytes_skipped
