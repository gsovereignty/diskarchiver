"""Read-only recursive filesystem walk (FR-S1, Pitfall 4/5).

Visits a source tree with ``os.scandir(follow_symlinks=False)`` in deterministic
**byte-lexicographic** order (so a resume re-walk is stable, D-13), recording for
each entry the NFC-normalized volume-relative path (plus raw bytes when they
differ, G-4), size, mtime, birthtime (via the Platform adapter, DD-11), and a
flags bitfield. Only *regular files* are marked for hashing. Symlinks are
recorded and flagged but **never traversed** (Pitfall 5); fifos/sockets/device
nodes are skipped entirely. This is the thin M0 walk — full raw-bytes/flags
fidelity (path_raw population depth, hidden/hardlink flags) is Plan 01-05.
"""

from __future__ import annotations

import os
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime

# flags bitfield (SPEC §10 files.flags). Only the two M0 bits are set here; the
# remaining bits (hardlink-dup, container, sensitive-hit) are later plans.
FLAG_SYMLINK = 1 << 0
FLAG_HIDDEN = 1 << 1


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
    """Yield :class:`WalkEntry` for every file/symlink under ``root`` (read-only)."""
    yield from _walk_dir(os.fspath(root), "", platform)


def _walk_dir(abs_dir: str, rel_prefix: str, platform) -> Iterator[WalkEntry]:
    try:
        with os.scandir(abs_dir) as it:
            entries = list(it)
    except OSError:
        # An unreadable directory is skipped here; per-file error capture (FR-S4)
        # and the read-error health monitor arrive in later plans.
        return
    entries.sort(key=lambda e: os.fsencode(e.name))
    for entry in entries:
        name = entry.name
        rel = name if not rel_prefix else f"{rel_prefix}/{name}"
        abs_path = os.path.join(abs_dir, name)

        if entry.is_symlink():
            # Recorded + flagged, NEVER traversed (Pitfall 5).
            yield _make_entry(entry, abs_path, rel, name, platform, is_regular=False,
                              extra_flags=FLAG_SYMLINK)
            continue
        if entry.is_dir(follow_symlinks=False):
            yield from _walk_dir(abs_path, rel, platform)
            continue
        if entry.is_file(follow_symlinks=False):
            yield _make_entry(entry, abs_path, rel, name, platform, is_regular=True,
                              extra_flags=0)
            continue
        # fifo / socket / device node: not a hashable object — skip entirely.


def _make_entry(
    entry: os.DirEntry,
    abs_path: str,
    rel: str,
    name: str,
    platform,
    *,
    is_regular: bool,
    extra_flags: int,
) -> WalkEntry:
    st = entry.stat(follow_symlinks=False)
    nfc, path_raw = _relpath_nfc(rel)
    flags = extra_flags
    if name.startswith("."):
        flags |= FLAG_HIDDEN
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
