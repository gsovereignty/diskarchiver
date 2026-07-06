"""Read-only recursive filesystem walk (FR-S1, Pitfall 4/5).

Visits a source tree with ``os.scandir(follow_symlinks=False)`` in deterministic
**byte-lexicographic** order (so a resume re-walk is stable, D-13), recording for
each entry the NFC-normalized volume-relative path (plus raw bytes when they
differ, G-4), size, mtime, birthtime (via the Platform adapter, DD-11), and a
flags bitfield (symlink / hidden / hardlink-dup / container).

Fidelity + safety (Plan 01-05):
  * ``path_raw`` (the original bytes) is stored only when it differs from NFC (G-4).
  * ``hardlink-dup`` is set on the *second and later* observation of a
    multi-link inode within one scan, via an intra-scan ``(st_dev, st_ino)``
    seen-set (B6/Q-30); the first observation is left unflagged.
  * Only *regular files* are marked for hashing. Symlinks are recorded and
    flagged but **never traversed** (Pitfall 5 / T-05-01 / V12); fifos, sockets,
    and device nodes are skipped entirely (T-05-02).
  * Directory recursion is guarded by ``realpath`` volume-containment plus a
    visited-directory ``(st_dev, st_ino)`` set, so an HFS+ directory hardlink or
    a symlinked directory can never loop or escape the source volume (Pitfall 5).
"""

from __future__ import annotations

import os
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime

# flags bitfield (SPEC §10 files.flags). symlink/hidden/hardlink-dup are set in
# the walk; container is set downstream once the MIME/kind signal is known
# (scan pipeline, Plan 01-05); sensitive-hit is M1 (FR-S11).
FLAG_SYMLINK = 1 << 0
FLAG_HIDDEN = 1 << 1
FLAG_HARDLINK_DUP = 1 << 2
FLAG_CONTAINER = 1 << 3
FLAG_SENSITIVE = 1 << 4  # reserved, populated M1 (FR-S11)


@dataclass(frozen=True)
class WalkEntry:
    """One observed filesystem entry (FR-S1).

    ``abs_path`` is the real on-disk path (used to hash the actual dirent, never
    a normalization round-trip); ``path`` is the NFC-normalized, '/'-separated,
    volume-relative path persisted to the catalog.
    """

    abs_path: str
    path: str
    path_raw: bytes | None
    size: int
    mtime: str | None
    birthtime: str | None
    flags: int
    is_regular: bool
    #: A metadata-read (``stat``) failure recorded as ``errno=<n>: <msg>`` (FR-S4).
    #: When set, the entry was still yielded (never raised) so the pipeline can
    #: write a durable ``files.error`` row and keep walking the healthy siblings —
    #: a single poison file must never abort the whole scan (T-08-01/G1/NFR-2).
    error: str | None = None


def _iso_utc(epoch: float | None) -> str | None:
    if epoch is None:
        return None
    return datetime.fromtimestamp(epoch, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _relpath_nfc(rel: str) -> tuple[str, bytes | None]:
    """Return (NFC path, raw bytes) — raw only when it differs from NFC (G-4)."""
    nfc = unicodedata.normalize("NFC", rel)
    raw = os.fsencode(rel)
    path_raw = raw if os.fsdecode(raw) != nfc else None
    return nfc, path_raw


def walk(root: str | os.PathLike[str], platform) -> Iterator[WalkEntry]:
    """Yield :class:`WalkEntry` for every file/symlink under ``root`` (read-only).

    The walk is symlink-safe (never traverses a symlink) and loop-safe (a
    directory is descended at most once per inode, and only while it resolves
    inside the source volume, Pitfall 5). Intra-scan hardlink-dup detection and
    directory-visited tracking share the caller's lifetime: one ``walk`` call ==
    one drive scan generation.
    """
    abs_root = os.path.abspath(os.fspath(root))
    root_real = os.path.realpath(abs_root)
    seen_inodes: set[tuple[int, int]] = set()  # (st_dev, st_ino) of file hardlinks
    visited_dirs: set[tuple[int, int]] = set()  # (st_dev, st_ino) of descended dirs
    yield from _walk_dir(abs_root, "", platform, root_real, seen_inodes, visited_dirs)


def _within_volume(path: str, root_real: str) -> bool:
    """True when ``path`` resolves inside the source volume rooted at ``root_real``."""
    real = os.path.realpath(path)
    return real == root_real or real.startswith(root_real + os.sep)


def _walk_dir(
    abs_dir: str,
    rel_prefix: str,
    platform,
    root_real: str,
    seen_inodes: set[tuple[int, int]],
    visited_dirs: set[tuple[int, int]],
) -> Iterator[WalkEntry]:
    try:
        with os.scandir(abs_dir) as it:
            entries = list(it)
    except OSError as exc:
        # FR-S4 file-vs-directory symmetry (WR-03): an unreadable directory must NOT
        # vanish silently — that would leave every file beneath it neither hashed nor
        # recorded as an error, a silent G1 completeness hole the scan would still
        # report 'complete' over. Yield a durable error entry for the directory itself
        # (mirroring the file-level stat guard in _make_entry): never descend, never
        # touch the source. The pipeline writes it as a files.error row and it becomes
        # a resume/reconciliation member so a still-unreadable subtree is re-affirmed.
        nfc, path_raw = _relpath_nfc(rel_prefix)
        flags = FLAG_HIDDEN if os.path.basename(abs_dir).startswith(".") else 0
        yield WalkEntry(
            abs_path=abs_dir,
            path=nfc,
            path_raw=path_raw,
            size=0,
            mtime=None,
            birthtime=None,
            flags=flags,
            is_regular=False,
            error=f"errno={exc.errno}: {exc.strerror} (directory unreadable)",
        )
        return
    entries.sort(key=lambda e: os.fsencode(e.name))
    for entry in entries:
        name = entry.name
        rel = name if not rel_prefix else f"{rel_prefix}/{name}"
        abs_path = os.path.join(abs_dir, name)

        if entry.is_symlink():
            # Recorded + flagged, NEVER resolved or traversed (Pitfall 5 / T-05-01).
            yield _make_entry(
                entry, abs_path, rel, name, platform, seen_inodes,
                is_regular=False, extra_flags=FLAG_SYMLINK,
            )
            continue
        if entry.is_dir(follow_symlinks=False):
            # Loop/escape guard: descend a real directory at most once, and only
            # while it stays inside the source volume (HFS+ dir-hardlink safety).
            try:
                dst = entry.stat(follow_symlinks=False)
                dir_key = (dst.st_dev, dst.st_ino)
            except OSError as exc:
                # A stat failure on a directory dirent (WR-03): record a durable error
                # entry rather than silently continuing, so the subtree is a machine-
                # checkable gap (G1). Never descend — with no inode key we cannot run
                # the loop/escape guard and cannot read it; the Pitfall 5 symlink and
                # volume-containment guards above stay intact and no source is written.
                nfc, path_raw = _relpath_nfc(rel)
                flags = FLAG_HIDDEN if name.startswith(".") else 0
                yield WalkEntry(
                    abs_path=abs_path,
                    path=nfc,
                    path_raw=path_raw,
                    size=0,
                    mtime=None,
                    birthtime=None,
                    flags=flags,
                    is_regular=False,
                    error=f"errno={exc.errno}: {exc.strerror} (directory unreadable)",
                )
                continue
            if dir_key in visited_dirs or not _within_volume(abs_path, root_real):
                continue
            visited_dirs.add(dir_key)
            yield from _walk_dir(
                abs_path, rel, platform, root_real, seen_inodes, visited_dirs
            )
            continue
        if entry.is_file(follow_symlinks=False):
            yield _make_entry(
                entry, abs_path, rel, name, platform, seen_inodes,
                is_regular=True, extra_flags=0,
            )
            continue
        # fifo / socket / device node: not a hashable object — skip entirely (T-05-02).


def _make_entry(
    entry: os.DirEntry,
    abs_path: str,
    rel: str,
    name: str,
    platform,
    seen_inodes: set[tuple[int, int]],
    *,
    is_regular: bool,
    extra_flags: int,
) -> WalkEntry:
    nfc, path_raw = _relpath_nfc(rel)
    try:
        st = entry.stat(follow_symlinks=False)
    except OSError as exc:
        # FR-S4: a metadata-read failure must NOT raise (that would abort the whole
        # scan and, since the path never reaches files.error, poison resume forever
        # — the exact T-08-01 DoS this milestone must survive). Mirror the guarded
        # directory-descent stat above: capture the errno on the entry and yield it,
        # so the pipeline writes a durable files.error row and keeps walking the
        # healthy siblings. No size/mtime/birthtime is available (stat failed); we
        # do NOT re-read the source, and symlinks stay unresolved (Pitfall 5).
        flags = extra_flags
        if name.startswith("."):
            flags |= FLAG_HIDDEN
        return WalkEntry(
            abs_path=abs_path,
            path=nfc,
            path_raw=path_raw,
            size=0,
            mtime=None,
            birthtime=None,
            flags=flags,
            is_regular=is_regular,
            error=f"errno={exc.errno}: {exc.strerror}",
        )
    flags = extra_flags
    if name.startswith("."):
        flags |= FLAG_HIDDEN
    # Intra-scan hardlink-dup: a multi-link inode seen for the 2nd+ time in this
    # scan is a duplicate observation of the same content (B6/Q-30). The first
    # observation is the canonical one and stays unflagged.
    if is_regular and st.st_nlink > 1:
        inode_key = (st.st_dev, st.st_ino)
        if inode_key in seen_inodes:
            flags |= FLAG_HARDLINK_DUP
        else:
            seen_inodes.add(inode_key)
    return WalkEntry(
        abs_path=abs_path,
        path=nfc,
        path_raw=path_raw,
        size=st.st_size,
        mtime=_iso_utc(st.st_mtime),
        birthtime=platform.read_birthtime(abs_path),
        flags=flags,
        is_regular=is_regular,
    )
