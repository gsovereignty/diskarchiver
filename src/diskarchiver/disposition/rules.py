"""Tier-1 disposition rules — FR-C9 vocabulary, directory verdicts, keep-dominance.

This module is the G1-critical decision surface. A wrong skip permanently loses
user data at drive retirement, so the design errs toward keep everywhere:

  * the FR-C9 v1 reason vocabulary is closed — :func:`skip` refuses any string
    outside :data:`SKIP_REASONS`, so no un-vocabularied category can ever reach
    ``classifications.category`` (T-02-04-05);
  * :func:`classify_directory` is the pure directory-granularity classifier
    (D2-01): backup-tree OS/cache patterns (only inside a confirmed tree),
    else skip:empty for empty dirs, else keep (D2-03 default-keep);
  * :func:`compose_object_dispositions` composes directory/sighting verdicts up
    to one disposition per unique object by **keep-dominance** (D2-02) — one
    keep sighting keeps the object; a skip must hold for every sighting — with
    the two absolute file-level rescue overrides applied in SQL: sensitive
    objects (``objects.sensitive=1``, FR-S11) and Time Machine members
    (``tree_instances.kind='backup:time-machine'``, FR-C10) are always kept.

Everything is pure / catalog-only: no OS calls, no source reads. The only
DB-touching code (:func:`compose_object_dispositions`) writes exclusively through
the single :class:`~diskarchiver.catalog.writer.CatalogWriter` with parameterized
SQL (ASVS V5); the keep-dominance query is a static module constant.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass

from diskarchiver import events
from diskarchiver.catalog.writer import CatalogWriter
from diskarchiver.disposition import junk

#: The keep disposition category (FR-C9).
KEEP = "keep"

#: FR-C9 v1 skip-reason vocabulary (SPEC §8.5). application/installer exist in the
#: vocabulary but are NOT auto-assigned in M1 (no Tier-1 backing) — Tier-2 (M2).
SKIP_REASONS = frozenset({"os", "application", "cache", "installer", "junk", "empty"})

#: Deterministic precedence used to pick ONE reason when several skip families
#: could apply to a single object across its sightings. Fixed severity/visibility
#: order (most-structural first); the only hard requirement is determinism.
_REASON_ORDER = ("os", "application", "installer", "cache", "junk", "empty")


def skip(reason: str) -> str:
    """Return the ``skip:<reason>`` category, guarding the closed vocabulary.

    Raises :class:`ValueError` for any ``reason`` not in :data:`SKIP_REASONS` so
    an invented reason can never reach ``classifications.category`` (T-02-04-05).
    """
    if reason not in SKIP_REASONS:
        raise ValueError("unknown disposition skip reason: " + repr(reason))
    return "skip:" + reason


def reason_precedence(reasons: set[str]) -> str:
    """Pick ONE reason from ``reasons`` by the fixed :data:`_REASON_ORDER`.

    Deterministic: independent of set iteration order. Raises :class:`ValueError`
    on an empty set (caller must only call this when at least one skip exists).
    """
    for candidate in _REASON_ORDER:
        if candidate in reasons:
            return candidate
    raise ValueError("reason_precedence called with no known reasons")


@dataclass(frozen=True)
class DirVerdict:
    """A directory-granularity Tier-1 verdict (D2-01)."""

    verdict: str  # KEEP or a "skip:<reason>" string
    reason: str | None  # bare reason for a skip, else None
    rule_id: str | None  # firing rule id, or None for default-keep


@dataclass(frozen=True)
class SightingVerdict:
    """A per-sighting verdict (file-level junk layered over the dir verdict)."""

    verdict: str
    rule_id: str


def _parent_and_name(path: str) -> tuple[str, str]:
    """Split a drive-relative path into (parent-dir, basename)."""
    normalized = path.replace("\\", "/")
    parent, _, name = normalized.rpartition("/")
    return parent, name


def _join(dir_rel_path: str, name: str) -> str:
    if dir_rel_path:
        return dir_rel_path.rstrip("/") + "/" + name
    return name


def classify_directory(
    dir_rel_path: str,
    dir_file_names: Iterable[str],
    is_in_backup_tree: bool,
    rulepack: dict,
) -> DirVerdict:
    """Pure Tier-1 directory decision (D2-01).

    Order:
      (a) inside a confirmed backup tree, a backup-tree OS/cache pattern → skip
          that reason;
      (b) else an empty directory (no file names left after excluding
          junk_always members) → skip:empty;
      (c) else KEEP (D2-03 default-keep on ambiguity).

    ``is_in_backup_tree`` is computed by the caller via
    :func:`junk.is_backup_tree_root`; this function stays pure and parameterized.
    It NEVER returns skip:junk — junk is a file-level verdict applied per-sighting
    in :func:`sighting_verdict` (D2-05), so junk stays invisible and file-level.
    """
    if is_in_backup_tree:
        reason = junk.match_backup_tree_pattern(dir_rel_path, rulepack)
        if reason is not None:
            rule_id = "rule:" + reason + ":backup-tree"
            return DirVerdict(skip(reason), reason, rule_id)

    non_junk = [
        n
        for n in dir_file_names
        if junk.match_junk_always(n, _join(dir_rel_path, n), rulepack) is None
    ]
    if not non_junk:
        return DirVerdict(skip("empty"), "empty", "rule:empty")

    return DirVerdict(KEEP, None, None)


def sighting_verdict(
    name: str,
    dir_rel_path: str,
    dir_file_names: list[str],
    is_in_backup_tree: bool,
    rulepack: dict,
) -> SightingVerdict:
    """Per-sighting resolution: file-level junk auto-filter over the dir verdict.

    Layers the D2-05 junk filter on top of the directory verdict: junk_always and
    AppleDouble-sibling matches auto-``skip:junk`` even inside a KEPT directory
    (invisibly, file-level); otherwise the sighting inherits its enclosing
    directory's verdict. The firing ``rule_id`` is carried alongside so the writer
    records which rule fired (junk rows get a ``rule:junk*`` source so the Gate-1
    manifest, 02-10, can hide them).
    """
    dv = classify_directory(dir_rel_path, dir_file_names, is_in_backup_tree, rulepack)
    return sighting_verdict_with_dir(name, dir_rel_path, dir_file_names, dv, rulepack)


def sighting_verdict_with_dir(
    name: str,
    dir_rel_path: str,
    dir_file_names: Iterable[str],
    dir_verdict: DirVerdict,
    rulepack: dict,
) -> SightingVerdict:
    """Per-sighting resolution given an ALREADY-COMPUTED directory verdict.

    Identical logic to :func:`sighting_verdict`, but the caller supplies
    ``dir_verdict`` (the pure-per-directory :func:`classify_directory` result) so it
    is computed ONCE per directory rather than once per member file — the O(D²)→O(D)
    fix for large flat directories (see compose loop). ``dir_file_names`` is only
    consulted by the AppleDouble sibling rule; pass the directory's sibling *set* for
    O(1) membership. The file-level junk auto-filter (junk_always, AppleDouble) still
    runs per name, so a junk file inside a KEPT directory is still skipped invisibly.
    """
    if junk.match_junk_always(name, _join(dir_rel_path, name), rulepack) is not None:
        return SightingVerdict(skip("junk"), "rule:junk")
    if junk.appledouble_verdict(name, dir_file_names) is not None:
        return SightingVerdict(skip("junk"), "rule:junk:appledouble")
    if dir_verdict.verdict == KEEP:
        return SightingVerdict(KEEP, dir_verdict.rule_id or "rule:default-keep")
    return SightingVerdict(dir_verdict.verdict, dir_verdict.rule_id or "rule:unknown")


# ── keep-dominance object-verdict composition (D2-02, FR-C9) ───────────────────
#
# The keep-dominance query is a STATIC module constant with fully parameterized
# inputs (ASVS V5 / T-02-04-04): paths, hashes and reasons never enter the SQL —
# per-sighting verdicts are computed in pure Python and staged in a TEMP table,
# and composition (with the two absolute overrides) runs in SQL. The two override
# branches — sensitive objects (o.sensitive=1, FR-S11) and Time Machine members
# (tree_instances.kind='backup:time-machine', FR-C10) — are the G1 correctness
# guarantee (T-02-04-03): a buried wallet or a TM member is force-kept even when
# every directory verdict is skip. They are inert until 02-06/02-07 populate the
# flags, but the branches MUST exist now.
KEEP_DOMINANCE_SQL = """
WITH resolved AS (
    SELECT
        sv.hash AS hash,
        CASE
            WHEN o.sensitive = 1 THEN 'keep'
            WHEN f.tree_instance_id IN (
                SELECT id FROM tree_instances WHERE kind = 'backup:time-machine'
            ) THEN 'keep'
            ELSE sv.verdict
        END AS resolved_verdict,
        sv.rule_id AS rule_id
    FROM sighting_verdicts sv
    JOIN files f ON f.id = sv.file_id
    JOIN objects o ON o.hash = sv.hash
)
SELECT
    hash,
    SUM(CASE WHEN resolved_verdict = 'keep' THEN 1 ELSE 0 END) AS keep_count,
    GROUP_CONCAT(
        CASE WHEN resolved_verdict <> 'keep'
             THEN substr(resolved_verdict, 6) || '|' || rule_id
        END, ';;'
    ) AS skip_pairs
FROM resolved
GROUP BY hash
"""

_CLASSIFICATION_UPSERT_SQL = (
    "INSERT INTO classifications "
    "(hash, stage, tier, source, category, confidence, input_digest, status, created_at) "
    "VALUES (?, 'disposition', 'rule', ?, ?, NULL, NULL, 'proposed', ?) "
    "ON CONFLICT(hash, stage, tier, source) DO UPDATE SET "
    "category=excluded.category, status='proposed', created_at=excluded.created_at"
)

_DISPOSITION_DELETE_SQL = (
    "DELETE FROM classifications WHERE hash=? AND stage='disposition' AND tier='rule'"
)


def _backup_qualifying_roots(drive_paths: list[str], markers: dict) -> list[str]:
    """Candidate tree roots on one drive that qualify as backup trees (G-11 gate).

    Candidate roots are the drive root ('') and every directory prefix observed on
    the drive. A root qualifies when :func:`junk.is_backup_tree_root` sees >=2
    markers among the paths beneath it. Returned longest-first so a sighting is
    resolved against its most-specific qualifying root. Detecting FEWER trees only
    ever keeps more (G1-safe); the >=2-marker gate bounds false skips.
    """
    roots: set[str] = {""}
    for raw in drive_paths:
        parts = [p for p in raw.replace("\\", "/").split("/") if p]
        for i in range(len(parts) - 1):
            roots.add("/".join(parts[: i + 1]))

    qualifying: list[str] = []
    for root in roots:
        prefix = "" if root == "" else root + "/"
        observed: set[str] = set()
        for raw in drive_paths:
            p = raw.replace("\\", "/")
            if root == "":
                observed.add(p)
            elif p == root:
                observed.add("")
            elif p.startswith(prefix):
                observed.add(p[len(prefix):])
        if junk.is_backup_tree_root(observed, markers):
            qualifying.append(root)
    qualifying.sort(key=len, reverse=True)
    return qualifying


def _resolve_backup(dir_path: str, qualifying_roots: list[str]) -> tuple[bool, str]:
    """Return (is_in_backup_tree, path-relative-to-tree-root) for a directory.

    Picks the longest qualifying root that is an ancestor of (or equal to)
    ``dir_path``; the returned relative path is what
    :func:`junk.match_backup_tree_pattern` matches against.
    """
    for root in qualifying_roots:  # longest-first
        if root == "":
            return True, dir_path
        if dir_path == root:
            return True, ""
        if dir_path.startswith(root + "/"):
            return True, dir_path[len(root) + 1:]
    return False, dir_path


def compose_object_dispositions(
    conn: sqlite3.Connection,
    writer: CatalogWriter,
    drive_id: int,
    rulepack: dict,
) -> int:
    """Compose one keep-dominance disposition per object sighted on ``drive_id``.

    Runs entirely on committed catalog rows — no source read, no OS call. Reads
    the drive's objects plus, because keep-dominance is GLOBAL (D2-02), every
    sighting of those hashes on every drive; computes per-sighting verdicts in
    pure Python using each drive's own backup-tree context and directory file
    sets; then composes to one verdict per object in SQL
    (:data:`KEEP_DOMINANCE_SQL`) with the sensitive / Time Machine overrides. Each
    object gets exactly one ``proposed`` ``stage='disposition' tier='rule'`` row,
    written through the single ``writer`` (SC1 coverage; FR-C2 idempotent).

    Returns the number of objects classified.

    Contract note: all direct-``conn`` work (temp tables, objects backfill,
    keep-dominance read, event) happens while the writer queue is empty (the
    writer thread never touches ``conn`` when idle); the mutating classification
    writes are submitted last, so the writer drains without racing this reader.
    """
    markers = {}
    section = rulepack.get("junk_in_os_backup_tree_only", {})
    if isinstance(section, dict):
        markers = section.get("backup_root_markers", {}) or {}

    # Fresh temp tables (idempotent across re-runs on the same connection).
    conn.execute("DROP TABLE IF EXISTS drive_hashes")
    conn.execute("DROP TABLE IF EXISTS sighting_verdicts")
    conn.execute("CREATE TEMP TABLE drive_hashes (hash BLOB PRIMARY KEY)")
    conn.execute(
        "CREATE TEMP TABLE sighting_verdicts "
        "(file_id INTEGER, hash BLOB, verdict TEXT, rule_id TEXT)"
    )

    target_hashes = [
        row[0]
        for row in conn.execute(
            "SELECT DISTINCT hash FROM files "
            "WHERE drive_id=? AND hash IS NOT NULL AND missing_since_scan_id IS NULL",
            (drive_id,),
        ).fetchall()
    ]
    if not target_hashes:
        events.emit(conn, "disposition-compose", str(drive_id), {"objects": 0})
        return 0
    conn.executemany(
        "INSERT OR IGNORE INTO drive_hashes(hash) VALUES(?)",
        [(h,) for h in target_hashes],
    )
    target_set = set(target_hashes)

    # Every sighting on every drive that holds any target hash (global dominance).
    sightings = conn.execute(
        "SELECT f.drive_id, f.id, f.path, f.hash, f.size, f.tree_instance_id "
        "FROM files f "
        "WHERE f.hash IS NOT NULL AND f.missing_since_scan_id IS NULL "
        "AND f.drive_id IN ("
        "  SELECT DISTINCT drive_id FROM files WHERE hash IN (SELECT hash FROM drive_hashes)"
        ")"
    ).fetchall()

    # Per-drive path lists + per-(drive,dir) file-name sets for context.
    drive_paths: dict[int, list[str]] = {}
    dir_files: dict[tuple[int, str], set[str]] = {}
    size_by_hash: dict[bytes, int] = {}
    for drv, _fid, path, h, size, _tid in sightings:
        drive_paths.setdefault(drv, []).append(path)
        parent, name = _parent_and_name(path)
        dir_files.setdefault((drv, parent), set()).add(name)
        size_by_hash.setdefault(h, size)

    # Backfill objects rows for every target hash so the FK holds and SC1 coverage
    # is guaranteed even if population by another pass has not run yet.
    conn.executemany(
        "INSERT OR IGNORE INTO objects(hash, size, state) VALUES(?,?, 'pending')",
        [(h, size_by_hash.get(h, 0)) for h in target_hashes],
    )

    backup_roots: dict[int, list[str]] = {
        drv: _backup_qualifying_roots(paths, markers) for drv, paths in drive_paths.items()
    }

    # Per-directory memo (the O(D²)→O(D) fix): the backup resolution and the
    # directory verdict (classify_directory) are pure functions of the directory,
    # not the individual file, so they are computed ONCE per (drive, parent) and
    # reused for every member sighting. Previously both — plus a fresh name-list
    # build — ran per file, making a D-file directory cost ~D² (killed a 20k-file
    # dir at 44 min CPU). Only the genuinely per-name junk/AppleDouble filter stays
    # in the loop. Verdicts are identical to the per-file path (same computation).
    verdict_rows: list[tuple] = []
    dir_memo: dict[tuple[int, str], tuple[str, set[str], DirVerdict]] = {}
    for drv, fid, path, h, _size, _tid in sightings:
        if h not in target_set:
            continue  # non-target sightings only supply context
        parent, name = _parent_and_name(path)
        memo_key = (drv, parent)
        cached = dir_memo.get(memo_key)
        if cached is None:
            in_backup, rel = _resolve_backup(parent, backup_roots[drv])
            sibling_set = dir_files[memo_key]  # already a set (see dir_files build)
            dir_rel = rel if in_backup else parent
            dir_verdict = classify_directory(dir_rel, sibling_set, in_backup, rulepack)
            cached = (dir_rel, sibling_set, dir_verdict)
            dir_memo[memo_key] = cached
        dir_rel, sibling_set, dir_verdict = cached
        sv = sighting_verdict_with_dir(name, dir_rel, sibling_set, dir_verdict, rulepack)
        verdict_rows.append((fid, h, sv.verdict, sv.rule_id))

    conn.executemany(
        "INSERT INTO sighting_verdicts(file_id, hash, verdict, rule_id) VALUES(?,?,?,?)",
        verdict_rows,
    )

    created_at = events.utc_now()
    class_rows: list[tuple] = []
    keeps = 0
    skips = 0
    for h, keep_count, skip_pairs in conn.execute(KEEP_DOMINANCE_SQL).fetchall():
        if keep_count and keep_count > 0:
            category = KEEP
            source = "rule:keep-dominance" if skip_pairs else "rule:default-keep"
            keeps += 1
        else:
            reason_to_rule: dict[str, str] = {}
            for pair in (skip_pairs or "").split(";;"):
                if not pair:
                    continue
                reason, _, rid = pair.partition("|")
                reason_to_rule[reason] = rid
            reason = reason_precedence(set(reason_to_rule))
            category = skip(reason)
            source = reason_to_rule[reason]
            skips += 1
        class_rows.append((h, source, category, created_at))

    # Audit event first (writer still idle → no conn race), then submit the
    # mutating writes: DELETE stale disposition-rule rows (a changed verdict must
    # not accrete a second row) before the upsert. The writer preserves submission
    # order within a flush, so DELETE lands before INSERT.
    events.emit(
        conn,
        "disposition-compose",
        str(drive_id),
        {"objects": len(class_rows), "keeps": keeps, "skips": skips},
    )
    hashes = [row[0] for row in class_rows]
    writer.submit(_DISPOSITION_DELETE_SQL, [(h,) for h in hashes])
    writer.submit(_CLASSIFICATION_UPSERT_SQL, class_rows)
    return len(class_rows)
