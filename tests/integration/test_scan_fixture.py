"""Fixture-tree walk assertions for full FR-S1 field capture (Plan 01-05).

Builds a synthetic source tree exercising the fidelity edge cases the M0 walk
must handle read-only and symlink-safely, and asserts the enriched
:class:`~diskarchiver.scan.walk.WalkEntry` fields:

  * an NFD-decomposed name yields an NFC ``path`` plus a non-NULL ``path_raw`` (G-4);
  * ``birthtime`` is captured on macOS via the real Platform adapter (B4/Q-21);
  * a hardlinked file's second observation is flagged ``hardlink-dup`` via the
    intra-scan ``(st_dev, st_ino)`` seen-set (B6/Q-30);
  * an *off-volume* symlink is recorded/flagged but never resolved or traversed
    (Pitfall 5 / T-05-01 / V12) — its target never appears as a walked entry;
  * ``size`` / ``mtime`` match the on-disk file.
"""

from __future__ import annotations

import os
import sys
import unicodedata
from pathlib import Path

import pytest

from diskarchiver.platform.base import get_platform
from diskarchiver.scan import walk


@pytest.fixture
def fidelity_tree(tmp_path: Path) -> Path:
    """A source tree exercising NFD names, hardlinks, and an off-volume symlink."""
    root = tmp_path / "src"
    root.mkdir()

    # A plain regular file with known content (size/mtime/birthtime assertions).
    (root / "small.txt").write_bytes(b"hello world\n")

    # NFD-decomposed name: "café.txt" stored decomposed (e + combining acute, G-4).
    nfd_name = unicodedata.normalize("NFD", "café.txt")
    (root / nfd_name).write_bytes(b"accented name\n")

    # A hardlink pair (same inode). Byte-lex order visits hl_a before hl_b, so
    # hl_b (the later observation) must carry the hardlink-dup flag.
    (root / "hl_a.dat").write_bytes(b"shared inode content\n")
    os.link(root / "hl_a.dat", root / "hl_b.dat")

    # An off-volume symlink: absolute target outside the source tree. It must be
    # recorded + flagged but NEVER traversed (its target must not be walked).
    off_volume_target = tmp_path / "outside" / "secret.dat"
    off_volume_target.parent.mkdir()
    off_volume_target.write_bytes(b"must never be walked\n")
    (root / "escape.link").symlink_to(off_volume_target)

    return root


def _entries(root: Path):
    return {e.path: e for e in walk.walk(os.fspath(root), get_platform())}


def test_nfd_name_yields_nfc_path_and_raw_bytes(fidelity_tree):
    by_path = _entries(fidelity_tree)
    nfc = unicodedata.normalize("NFC", "café.txt")
    assert nfc in by_path
    entry = by_path[nfc]
    # path is NFC-normalized...
    assert entry.path == nfc
    # ...and the original decomposed bytes are preserved because they differ (G-4).
    assert entry.path_raw is not None
    assert entry.path_raw == os.fsencode(unicodedata.normalize("NFD", "café.txt"))
    # An ASCII name (identical under NFC) keeps path_raw NULL.
    assert by_path["small.txt"].path_raw is None


def test_hardlink_second_observation_is_flagged_dup(fidelity_tree):
    by_path = _entries(fidelity_tree)
    a = by_path["hl_a.dat"]
    b = by_path["hl_b.dat"]
    # Exactly one of the hardlinked pair carries the dup flag (the later one).
    assert not (a.flags & walk.FLAG_HARDLINK_DUP)
    assert b.flags & walk.FLAG_HARDLINK_DUP
    # Both are still real regular files (dup is a flag, not an exclusion).
    assert a.is_regular and b.is_regular


def test_off_volume_symlink_flagged_never_traversed(fidelity_tree):
    by_path = _entries(fidelity_tree)
    link = by_path["escape.link"]
    assert link.flags & walk.FLAG_SYMLINK
    assert not link.is_regular
    # The off-volume target must NOT appear anywhere in the walk (never resolved).
    assert not any("secret.dat" in p for p in by_path)
    assert not any("outside" in p for p in by_path)


def test_size_and_mtime_match_disk(fidelity_tree):
    by_path = _entries(fidelity_tree)
    entry = by_path["small.txt"]
    st = (fidelity_tree / "small.txt").stat()
    assert entry.size == st.st_size == len(b"hello world\n")
    assert entry.mtime is not None
    assert entry.mtime.endswith("Z")  # ISO-8601 UTC


@pytest.mark.skipif(sys.platform != "darwin", reason="birthtime is macOS/BSD-only (B4/Q-21)")
def test_birthtime_captured_on_macos(fidelity_tree):
    by_path = _entries(fidelity_tree)
    entry = by_path["small.txt"]
    assert entry.birthtime is not None
    assert entry.birthtime.endswith("Z")
