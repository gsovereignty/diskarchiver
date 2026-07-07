"""macOS bundle detection (FR-S7, SPEC §12.4).

A *bundle* is a directory the OS presents as one atomic object — a
``.photoslibrary``, a ``.sparsebundle``, an ``.app`` — that MUST be kept and placed
as a single unit and never deduped member-by-member (G-8). This module recognizes
two detection bases, both pure predicates over data the walk already has:

  * **is_dir + suffix** — a suffix from ``bundles.toml`` counts ONLY when the path
    is a directory. ``.pages``/``.numbers``/``.key`` and ``.band`` exist as *both*
    packages and flat files, so the ``is_dir`` guard is load-bearing (a flat
    ``Report.pages`` is a zip document, not a bundle).
  * **name + marker** — pre-bundle-era libraries (iPhoto ≤8, iTunes) are plain
    folders with no telling suffix; they are identified by folder *name* plus a
    marker child file (e.g. ``AlbumData.xml``).

``flat_never_bundles`` suffixes (``.dmg``/``.sparseimage``/``.ipa``/``.xip``) look
bundle-ish but are single files — they are containers (see :mod:`containers`), never
bundles, even if some tool created a directory with that suffix.

The module is pure: ``child_names`` (the directory listing) and member hashes are
injected by the caller (single-touch G2) — nothing here re-stats or re-reads the
source. Persistence — the ``tree_instances`` INSERT and the
``files.tree_instance_id`` / ``files.bundle_root`` UPDATE — is wired through the
single ``CatalogWriter`` in the ``capture`` verb (02-12); this module only produces
the row descriptor and member associations that writer consumes.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from diskarchiver.disposition import treehash

#: Rule-pack keys handled specially by :meth:`BundleConfig.from_sections`; every
#: other list-of-strings section is treated as a suffix family (FR-S7 curated list).
_FLAT_NEVER_KEY = "flat_never_bundles"
_NAME_MARKER_KEY = "name_marker_bundles"

_WHITESPACE_RE = re.compile(r"\s+")


@dataclass(frozen=True, slots=True)
class BundleConfig:
    """Normalized, injected bundle rule-pack (decoupled from the file loader).

    ``suffixes`` and ``flat_never`` hold lowercased, dot-prefixed extensions;
    ``name_markers`` maps a folder name to the marker child that identifies it.
    """

    suffixes: frozenset[str]
    flat_never: frozenset[str]
    name_markers: Mapping[str, str]

    @classmethod
    def from_sections(cls, sections: Mapping[str, object]) -> BundleConfig:
        """Build from a parsed ``bundles.toml`` ``sections`` mapping.

        Every list-of-strings section other than ``flat_never_bundles`` is folded
        into the suffix set (so new families need no code change);
        ``flat_never_bundles`` and ``name_marker_bundles`` are handled by key.
        Scalar keys (e.g. a stray ``version``) are ignored.
        """
        suffixes: set[str] = set()
        flat_never: set[str] = set()
        name_markers: dict[str, str] = {}
        for key, value in sections.items():
            if key == _NAME_MARKER_KEY:
                for entry in value or []:  # type: ignore[union-attr]
                    if isinstance(entry, Mapping) and "name" in entry and "marker" in entry:
                        name_markers[str(entry["name"])] = str(entry["marker"])
                continue
            if not isinstance(value, (list, tuple)):
                continue
            normalized = {str(ext).lower() for ext in value if isinstance(ext, str)}
            if key == _FLAT_NEVER_KEY:
                flat_never |= normalized
            else:
                suffixes |= normalized
        return cls(
            suffixes=frozenset(suffixes),
            flat_never=frozenset(flat_never),
            name_markers=name_markers,
        )


@dataclass(frozen=True, slots=True)
class BundleMatch:
    """A positive bundle detection. ``basis`` ∈ {"suffix", "name-marker"}."""

    kind: str
    basis: str


@dataclass(frozen=True, slots=True)
class TreeInstanceRow:
    """Descriptor for one ``tree_instances`` row (persisted by 02-12)."""

    root_path: str
    kind: str
    tree_hash: bytes
    member_count: int
    total_bytes: int
    max_mtime: str | None
    incomplete: bool


@dataclass(frozen=True, slots=True)
class MemberAssociation:
    """A member's back-reference to its bundle root (``files.bundle_root``)."""

    file_relpath: str
    bundle_root: str


def _slug(name: str) -> str:
    """Lowercase and hyphenate whitespace: ``"iPhoto Library"`` → ``iphoto-library``."""
    return _WHITESPACE_RE.sub("-", name.strip().lower())


def classify_bundle(
    rel_path: str,
    name: str,
    is_dir: bool,
    child_names: Iterable[str],
    cfg: BundleConfig,
) -> BundleMatch | None:
    """Classify ``name`` as a bundle, or return ``None``.

    Order matters: a ``flat_never_bundles`` suffix short-circuits to ``None`` (it is
    a container) before any is_dir/suffix or name+marker rule runs.
    """
    ext = os.path.splitext(name)[1].lower()
    if ext and ext in cfg.flat_never:
        return None  # container-family single file — never a bundle (FR-S8)
    if is_dir and ext and ext in cfg.suffixes:
        return BundleMatch(kind=f"bundle:{ext[1:]}", basis="suffix")
    if is_dir:
        marker = cfg.name_markers.get(name)
        if marker is not None and marker in set(child_names):
            return BundleMatch(kind=f"bundle:{_slug(name)}", basis="name-marker")
    return None


def assemble_tree_instance(
    root_path: str,
    kind: str,
    members: Sequence[treehash.Member],
) -> tuple[TreeInstanceRow, list[MemberAssociation]]:
    """Fold ``members`` into one :class:`TreeInstanceRow` + per-member associations.

    The row's identity is :func:`treehash.compute_tree_hash` over ``members``; every
    member is bound back to ``root_path`` via a :class:`MemberAssociation`, proving
    the bundle is emitted as a single atomic unit (G-8) — its members never surface
    as independent objects for dedup.
    """
    result = treehash.compute_tree_hash(members)
    row = TreeInstanceRow(
        root_path=root_path,
        kind=kind,
        tree_hash=result.tree_hash,
        member_count=result.member_count,
        total_bytes=result.total_bytes,
        max_mtime=result.max_mtime,
        incomplete=result.incomplete,
    )
    associations = [
        MemberAssociation(file_relpath=member.relpath, bundle_root=root_path)
        for member in members
    ]
    return row, associations
