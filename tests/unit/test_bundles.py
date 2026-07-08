"""macOS bundle detection (FR-S7, SPEC §12.4).

A bundle is an atomic multi-file unit (a ``.photoslibrary``, ``.sparsebundle`` …)
that MUST be kept/placed as one object and never deduped member-by-member (G-8).
Detection has two bases:

  * **is_dir + suffix** — a suffix from ``bundles.toml`` counts ONLY when the path
    is a directory. ``.pages``/``.pkg``/``.band`` exist as both packages and flat
    files, so ``is_dir`` is load-bearing.
  * **name + marker** — pre-bundle-era libraries (iPhoto/iTunes) are plain folders
    identified by name plus a marker child file (e.g. ``AlbumData.xml``).

``flat_never_bundles`` suffixes (``.dmg``/``.ipa``/``.xip``) are never bundles —
they are containers (containers.py). Config is injected; no file load, no OS.
"""

from __future__ import annotations

from diskarchiver.disposition import treehash
from diskarchiver.disposition.bundles import (
    BundleConfig,
    MemberAssociation,
    TreeInstanceRow,
    assemble_tree_instance,
    classify_bundle,
)

# An in-test config dict mirroring config/bundles.toml (the parsed rule-pack shape).
_SECTIONS = {
    "media_libraries": [".photoslibrary", ".aplibrary", ".fcpbundle"],
    "audio_projects": [".band", ".logicx"],
    "documents": [".pages", ".numbers", ".key", ".rtfd"],
    "disk_and_vm": [".sparsebundle", ".vmwarevm"],
    "flat_never_bundles": [".dmg", ".sparseimage", ".ipa", ".xip"],
    "name_marker_bundles": [
        {"name": "iPhoto Library", "marker": "AlbumData.xml"},
        {"name": "iTunes", "marker": "iTunes Library.itl"},
    ],
}


def _cfg() -> BundleConfig:
    return BundleConfig.from_sections(_SECTIONS)


def test_dir_suffix_is_bundle() -> None:
    match = classify_bundle("Photos/My.photoslibrary", "My.photoslibrary", True, [], _cfg())
    assert match is not None
    assert match.kind == "bundle:photoslibrary"
    assert match.basis == "suffix"


def test_flat_suffix_is_not_bundle() -> None:
    # .pages exists as a flat zip: is_dir=False ⇒ NOT a bundle.
    match = classify_bundle("Docs/Report.pages", "Report.pages", False, [], _cfg())
    assert match is None


def test_dir_pages_is_bundle() -> None:
    # Same suffix, directory form IS a bundle.
    match = classify_bundle("Docs/Report.pages", "Report.pages", True, [], _cfg())
    assert match is not None
    assert match.kind == "bundle:pages"
    assert match.basis == "suffix"


def test_name_marker_bundle_detected() -> None:
    match = classify_bundle(
        "Pictures/iPhoto Library", "iPhoto Library", True,
        ["AlbumData.xml", "Originals", "Masters"], _cfg(),
    )
    assert match is not None
    assert match.kind == "bundle:iphoto-library"
    assert match.basis == "name-marker"


def test_name_marker_absent_not_detected() -> None:
    match = classify_bundle(
        "Pictures/iPhoto Library", "iPhoto Library", True,
        ["Originals", "Masters"], _cfg(),
    )
    assert match is None


def test_flat_never_bundle_excluded_even_if_dir() -> None:
    for name, _ext in (("Installer.dmg", "dmg"), ("App.ipa", "ipa"), ("Update.xip", "xip")):
        # Even if is_dir were True, a flat_never_bundles suffix is never a bundle.
        assert classify_bundle(f"X/{name}", name, True, [], _cfg()) is None
        assert classify_bundle(f"X/{name}", name, False, [], _cfg()) is None


def test_case_insensitive_suffix() -> None:
    match = classify_bundle("A/B.PhotosLibrary", "B.PhotosLibrary", True, [], _cfg())
    assert match is not None
    assert match.kind == "bundle:photoslibrary"


def test_plain_folder_is_not_bundle() -> None:
    assert classify_bundle("Docs/Vacation", "Vacation", True, ["a.jpg"], _cfg()) is None


def test_assemble_tree_instance_binds_all_members() -> None:
    root = "Photos/My.photoslibrary"
    members = [
        treehash.Member("database/Photos.sqlite", bytes([1]) * 32, 100, "2021-01-01T00:00:00Z"),
        treehash.Member("originals/a.jpg", bytes([2]) * 32, 200, "2022-02-02T00:00:00Z"),
        treehash.Member("originals/b.jpg", bytes([3]) * 32, 300, "2020-03-03T00:00:00Z"),
    ]
    row, assocs = assemble_tree_instance(root, "bundle:photoslibrary", members)

    assert isinstance(row, TreeInstanceRow)
    assert row.root_path == root
    assert row.kind == "bundle:photoslibrary"
    expected = treehash.compute_tree_hash(members)
    assert row.tree_hash == expected.tree_hash
    assert row.member_count == 3
    assert row.total_bytes == 600
    assert row.max_mtime == "2022-02-02T00:00:00Z"
    assert row.incomplete is False

    # Atomic-unit proof: every member is bound back to the one bundle root.
    assert len(assocs) == 3
    assert all(isinstance(a, MemberAssociation) for a in assocs)
    assert {a.bundle_root for a in assocs} == {root}
    assert {a.file_relpath for a in assocs} == {m.relpath for m in members}


def test_assemble_propagates_incomplete() -> None:
    root = "Photos/Broken.photoslibrary"
    members = [
        treehash.Member("a.jpg", bytes([1]) * 32, 10, "2021-01-01T00:00:00Z"),
        treehash.Member("locked.jpg", None, 20, None, errno=13),
    ]
    row, _ = assemble_tree_instance(root, "bundle:photoslibrary", members)
    assert row.incomplete is True
    assert row.member_count == 2
