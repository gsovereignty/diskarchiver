"""Container detection (FR-S8, OR-3).

A *container* (zip/dmg/iso/mbox/PST/…) is ingested whole in v1 — recursive hashing
inside it is out of scope (OR-3). This module adds two cheap decisions on top of the
M0 ``kind=='archive'`` signal:

  * ``zip_members`` — enumerate a zip's *central directory* (member names only) via
    stdlib ``zipfile.ZipFile(...).infolist()``. This reads O(entries), never
    extracts or decompresses a single member byte (a zip-bomb guard, T-02-05-02),
    and returns ``None`` on a corrupt/missing file rather than raising.
  * ``is_container`` — True for ``kind=='archive'``, for a ``flat_never_bundles``
    suffix (``.dmg``/``.ipa``/``.xip``), or for the OR-3 whole-ingest families
    (``.mbox``/``.pst``/``.iso``). tar/7z/rar are flagged container but NOT
    enumerated — only zip listing is cheap.

No source WRITE, no DB: the central-directory open is read-only (NFR-1/DD-5).
"""

from __future__ import annotations

import tarfile
import zipfile
from pathlib import Path

from diskarchiver.disposition.bundles import BundleConfig
from diskarchiver.disposition.containers import is_container, zip_members

_CFG = BundleConfig.from_sections(
    {"flat_never_bundles": [".dmg", ".sparseimage", ".ipa", ".xip"]}
)


def _make_zip(path: Path, names: list[str]) -> None:
    with zipfile.ZipFile(path, "w") as z:
        for name in names:
            z.writestr(name, b"payload-bytes")


def test_zip_members_enumerates_central_directory(tmp_path: Path) -> None:
    zpath = tmp_path / "photos.zip"
    names = ["a.jpg", "sub/b.jpg", "sub/c.txt"]
    _make_zip(zpath, names)
    members = zip_members(str(zpath))
    assert members is not None
    assert sorted(members) == sorted(names)


def test_zip_members_corrupt_returns_none(tmp_path: Path) -> None:
    bad = tmp_path / "corrupt.zip"
    bad.write_bytes(b"PK\x03\x04 not really a zip \x00\x01")
    assert zip_members(str(bad)) is None


def test_zip_members_missing_returns_none(tmp_path: Path) -> None:
    assert zip_members(str(tmp_path / "does-not-exist.zip")) is None


def test_zip_members_directory_path_returns_none(tmp_path: Path) -> None:
    # A directory is not a readable zip: OSError swallowed → None, never raised.
    assert zip_members(str(tmp_path)) is None


def test_tar_is_container_but_not_enumerated(tmp_path: Path) -> None:
    tpath = tmp_path / "archive.tar"
    with tarfile.open(tpath, "w") as t:
        member = tmp_path / "f.txt"
        member.write_bytes(b"x")
        t.add(member, arcname="f.txt")
    # OR-3: tar is flagged a container...
    assert is_container("archive", ".tar", _CFG) is True
    # ...but the cheap zip enumerator does NOT enumerate it (returns None).
    assert zip_members(str(tpath)) is None


def test_is_container_flat_never_bundles() -> None:
    # .ipa/.dmg are containers even when MIME-derived kind is not "archive".
    assert is_container(None, ".ipa", _CFG) is True
    assert is_container("other", ".dmg", _CFG) is True
    assert is_container(None, ".xip", _CFG) is True


def test_is_container_or3_whole_ingest_families() -> None:
    for suffix in (".mbox", ".pst", ".iso"):
        assert is_container(None, suffix, _CFG) is True


def test_is_container_archive_kind() -> None:
    assert is_container("archive", ".zip", _CFG) is True


def test_is_container_false_for_ordinary_file() -> None:
    assert is_container("image", ".jpg", _CFG) is False
    assert is_container(None, ".txt", _CFG) is False


def test_is_container_suffix_case_insensitive() -> None:
    assert is_container(None, ".IPA", _CFG) is True
    assert is_container(None, ".ISO", _CFG) is True
