"""Time Machine detection — record protected trees, force-keep members (FR-S12/FR-C10).

M1 scope is **detection + force-keep ONLY** (D2-04): this module recognizes macOS
Time Machine backup trees and records each as one
``tree_instances(kind='backup:time-machine')`` row whose members are tagged with
``files.tree_instance_id`` and exempted from ALL skip rules via
:func:`is_protected_tree_member`. It writes NO archive layout — the lossless
FR-C10 *folding* (latest/, versions/, snapshots/*.tsv) is M3.

Two eras are covered:

  * **HFS+** — a ``Backups.backupdb/<machine>/<snapshot>/…`` directory-hardlink
    layout. Its members are already in the catalog ``files`` table (the scan walk
    descends each ``(st_dev, st_ino)`` inode once and flags repeat file inodes
    ``FLAG_HARDLINK_DUP``, so shared bytes are read ~1×, defeating the G-18a
    read-amplification hazard — this module RELIES on that, it does not re-walk).
    One row is recorded per ``(machine, snapshot)`` and every member is tagged.

  * **APFS** — Time Machine snapshots enumerated via
    :meth:`Platform.list_time_machine_snapshots` and mounted read-only via
    :meth:`Platform.mount_time_machine_snapshot` (``mount_apfs -s``, NEVER
    ``-o noowners``). Clones have distinct inodes, so byte-level dedup is deferred
    to the CAS/BLAKE3 pass — here we record detection only.

Time Machine disks are **macOS-attach-only** (NG7): on any other host the platform
adapter's degrade defaults yield no TM recognition, and this detector emits exactly
ONE warning and no-ops (zero ``tree_instances`` rows). The source is NEVER written
(NFR-1/DD-5): recognition reads catalog rows and, for APFS, a read-only mount only.

All writes funnel through the single injected :class:`CatalogWriter` with
parameterized SQL (ASVS V5); no second write connection is ever opened.
"""

from __future__ import annotations

import logging
import re
import sqlite3
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from diskarchiver import events
from diskarchiver.catalog.writer import CatalogWriter
from diskarchiver.disposition import treehash
from diskarchiver.scan import hasher, walk

_log = logging.getLogger("diskarchiver.disposition.timemachine")

#: The verbatim SPEC §10 tree-instance kind for a Time Machine backup (FR-S12).
TIME_MACHINE_KIND = "backup:time-machine"

#: The HFS+ Time Machine root directory component (§FR-S12).
_BACKUPS_DIR = "Backups.backupdb"

#: Parses a leading ``errno=<n>`` out of a ``files.error`` string (walk format).
_ERRNO_RE = re.compile(r"\Aerrno=(\d+)")

_TREE_INSERT_SQL = (
    "INSERT OR IGNORE INTO tree_instances "
    "(drive_id, root_path, kind, tree_hash, member_count, total_bytes, max_mtime, incomplete) "
    "VALUES (?,?,?,?,?,?,?,?)"
)

# Member tagging resolves the tree id by the UNIQUE(drive_id, root_path) key in a
# subquery, so it is order-independent of ``lastrowid`` and idempotent on re-run.
# The single writer preserves submission order within a flush (INSERT key first),
# so the row exists by the time this UPDATE executes.
_MEMBER_TAG_SQL = (
    "UPDATE files SET tree_instance_id = "
    "(SELECT id FROM tree_instances WHERE drive_id=? AND root_path=?) "
    "WHERE drive_id=? AND path=?"
)

#: Injected file-hasher seam (APFS snapshot members): ``(abs_path, size) -> digest``.
HashFileFn = Callable[[str, int], bytes]

#: Injected tree-hash fold seam: ``Iterable[Member] -> TreeHashResult`` (02-05 shares
#: the canonical fold so HFS+ and APFS trees hash identically across drives).
TreeHashFn = Callable[[Iterable[treehash.Member]], treehash.TreeHashResult]


@dataclass(frozen=True)
class TimeMachineResult:
    """Outcome of a :func:`detect_time_machine` pass."""

    trees_recorded: int
    members_tagged: int
    skipped_nonmacos: bool = False


def is_protected_tree_member(kind: str | None) -> bool:
    """The FR-C10 force-keep predicate: is ``kind`` a Time Machine tree? (D2-04).

    Returns ``True`` iff ``kind == 'backup:time-machine'``. This is the absolute
    keep override the disposition verdict (02-04) and the ``capture`` per-entry
    handler (02-12) consume so a Time Machine member is ``keep`` even when its
    enclosing directory matches a ``skip:*`` rule — zero skips inside a detected
    TM tree (FR-C10/G1). Pure and dependency-free so 02-04 can import it without
    pulling in platform code.
    """
    return kind == TIME_MACHINE_KIND


def _parse_errno(error: str | None) -> int | None:
    if not error:
        return None
    m = _ERRNO_RE.match(error)
    return int(m.group(1)) if m else None


def _parse_tm_path(path: str) -> tuple[str, str] | None:
    """Split an HFS+ TM path into ``(snapshot_root, member_relpath)`` or ``None``.

    ``…/Backups.backupdb/<machine>/<snapshot>/<member…>`` → the snapshot root is
    everything up to and including ``<snapshot>``; the member relpath is
    snapshot-root-relative (so identical snapshots hash identically across drives).
    Returns ``None`` when the path is not a member inside a snapshot (e.g. the
    ``Backups.backupdb`` dir itself, or a machine/snapshot dir with no member).
    """
    parts = [p for p in path.replace("\\", "/").split("/") if p]
    try:
        idx = parts.index(_BACKUPS_DIR)
    except ValueError:
        return None
    if len(parts) < idx + 4:  # need machine, snapshot, and >=1 member component
        return None
    root_path = "/".join(parts[: idx + 3])
    member_relpath = "/".join(parts[idx + 3 :])
    return root_path, member_relpath


def _find_hfs_groups(
    conn: sqlite3.Connection, drive_id: int
) -> dict[str, list[tuple[str, treehash.Member]]]:
    """Group catalogued HFS+ TM members by snapshot root.

    Returns ``{snapshot_root: [(member_file_path, Member), …]}`` — the file path is
    kept alongside each :class:`treehash.Member` so members can be tagged by exact
    path. Read-only over committed catalog rows (no source read, no OS call).
    """
    rows = conn.execute(
        "SELECT path, size, mtime, hash, error FROM files "
        "WHERE drive_id=? AND missing_since_scan_id IS NULL AND path LIKE ?",
        (drive_id, f"%{_BACKUPS_DIR}/%"),
    ).fetchall()
    groups: dict[str, list[tuple[str, treehash.Member]]] = {}
    for path, size, mtime, h, error in rows:
        parsed = _parse_tm_path(path)
        if parsed is None:
            continue
        root_path, relpath = parsed
        member = treehash.Member(
            relpath=relpath,
            member_hash=bytes(h) if h is not None else None,
            size=int(size or 0),
            mtime=mtime,
            errno=_parse_errno(error),
        )
        groups.setdefault(root_path, []).append((path, member))
    return groups


def _record_tree(
    writer: CatalogWriter,
    *,
    drive_id: int,
    root_path: str,
    members: list[treehash.Member],
    tree_hash_fn: TreeHashFn,
) -> None:
    """Submit one ``tree_instances`` INSERT for ``root_path`` (idempotent)."""
    result = tree_hash_fn(members)
    writer.submit(
        _TREE_INSERT_SQL,
        [
            (
                drive_id,
                root_path,
                TIME_MACHINE_KIND,
                result.tree_hash,
                result.member_count,
                result.total_bytes,
                result.max_mtime,
                1 if result.incomplete else 0,
            )
        ],
    )


def _walk_snapshot_members(
    mount_point: str, platform, hash_file_fn: HashFileFn
) -> list[treehash.Member]:
    """Enumerate members of a mounted APFS snapshot (read-only walk + hash).

    Uses the shared read-only :func:`scan.walk.walk` (never traverses a symlink,
    descends each inode once). An entry that errored during the walk, or whose hash
    read fails, folds a sentinel via ``member_hash=None`` (Pattern 4) rather than
    aborting the whole tree (G1). Never writes to the source.
    """
    members: list[treehash.Member] = []
    for entry in walk.walk(mount_point, platform):
        if not entry.is_regular:
            continue
        member_hash: bytes | None = None
        errno: int | None = _parse_errno(entry.error)
        if entry.error is None:
            try:
                member_hash = hash_file_fn(entry.abs_path, entry.size)
            except OSError as exc:  # unreadable snapshot member → sentinel, keep going
                errno = exc.errno
        members.append(
            treehash.Member(
                relpath=entry.path,
                member_hash=member_hash,
                size=entry.size,
                mtime=entry.mtime,
                errno=errno,
            )
        )
    return members


def detect_time_machine(
    writer: CatalogWriter,
    conn: sqlite3.Connection,
    *,
    drive_id: int,
    mount: str,
    platform,
    tree_hash_fn: TreeHashFn = treehash.compute_tree_hash,
    hash_file_fn: HashFileFn = hasher.hash_file,
) -> TimeMachineResult:
    """Detect Time Machine trees on ``drive_id`` and record them protected (FR-S12).

    Routes by variant: HFS+ ``Backups.backupdb`` members already in the catalog are
    grouped per snapshot, recorded, and tagged; APFS snapshots are enumerated and
    mounted read-only and recorded (detection only). On a non-macOS host — a
    TM-shaped catalog layout is present but the platform adapter cannot vouch for TM
    handling (``is_time_machine_volume`` False, the degrade default) — emits exactly
    ONE warning and writes zero ``tree_instances`` rows (NG7, macOS-attach-only).

    All reads happen on ``conn`` while the writer queue is idle; events are emitted
    on ``conn`` before the mutating writes are submitted, matching the single-writer
    discipline (no ``conn`` race). Never writes to the source (NFR-1/DD-5).
    """
    hfs_groups = _find_hfs_groups(conn, drive_id)
    tm_shaped_by_catalog = bool(hfs_groups)
    platform_recognizes = platform.is_time_machine_volume(mount)

    if not (tm_shaped_by_catalog or platform_recognizes):
        return TimeMachineResult(trees_recorded=0, members_tagged=0)

    # macOS-attach-only gate (NG7): a TM layout is present in the catalog but the
    # platform cannot vouch for TM handling → non-macOS host. Warn once, write none.
    if tm_shaped_by_catalog and not platform_recognizes:
        _log.warning(
            "Time Machine layout on drive %s is macOS-attach-only; skipping on this "
            "host (attach on macOS to record protected backup trees).",
            drive_id,
        )
        events.emit(
            conn,
            "tree-tm-skipped-nonmacos",
            str(drive_id),
            {"roots": sorted(hfs_groups), "reason": "macOS-attach-only (NG7)"},
        )
        return TimeMachineResult(trees_recorded=0, members_tagged=0, skipped_nonmacos=True)

    trees = 0
    members_tagged = 0
    insert_events: list[tuple[str, int]] = []  # (root_path, member_count) for audit
    tag_rows: list[tuple[int, str, int, str]] = []
    tree_specs: list[tuple[str, list[treehash.Member]]] = []

    # ── HFS+ era: members are already in the catalog ──────────────────────────
    for root_path, entries in sorted(hfs_groups.items()):
        members = [m for _path, m in entries]
        tree_specs.append((root_path, members))
        insert_events.append((root_path, len(members)))
        for file_path, _m in entries:
            tag_rows.append((drive_id, root_path, drive_id, file_path))
        trees += 1
        members_tagged += len(entries)

    # ── APFS era: enumerate + mount read-only, record one row per snapshot ─────
    if platform_recognizes:
        device = getattr(platform, "resolve_device_node", lambda _m: None)(mount) or ""
        for snap in platform.list_time_machine_snapshots(mount):
            with platform.mount_time_machine_snapshot(device, snap.snapshot_stamp) as mp:
                if not mp:
                    continue  # mount failed / non-macOS degrade → skip this snapshot
                members = _walk_snapshot_members(mp, platform, hash_file_fn)
                root_path = f"apfs-snapshot:{snap.machine}/{snap.snapshot_stamp}"
                tree_specs.append((root_path, members))
                insert_events.append((root_path, len(members)))
                trees += 1

    # Emit audit events on conn while the writer is idle (rules.py discipline),
    # then submit the mutating INSERTs before the member-tag UPDATEs so the tree
    # rows exist by the time the tag subquery resolves.
    for root_path, member_count in insert_events:
        events.emit(
            conn,
            "tree-detected",
            root_path,
            {"drive_id": drive_id, "kind": TIME_MACHINE_KIND, "member_count": member_count},
        )
    for root_path, members in tree_specs:
        _record_tree(
            writer,
            drive_id=drive_id,
            root_path=root_path,
            members=members,
            tree_hash_fn=tree_hash_fn,
        )
    if tag_rows:
        writer.submit(_MEMBER_TAG_SQL, tag_rows)

    return TimeMachineResult(trees_recorded=trees, members_tagged=members_tagged)
