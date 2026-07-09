"""Merkle tree-hash for atomic multi-file units (Q-29, SPEC §12.4).

The ``tree_hash`` is the cross-drive *identity* of a bundle or container: a single
32-byte BLAKE3 digest folded over the unit's members. Identical structure on two
drives yields a byte-identical hash, so identical bundles collapse to one placement
while diverged copies are recognized as versions (§12.4).

Design (RESEARCH Pattern 4):

  * **Deterministic order.** Members are sorted by ``os.fsencode(relpath)``
    (byte-lexicographic), matching the walk's canonical order (scan/walk.py:133),
    so the hash never depends on the order members were supplied in.
  * **Unambiguous framing.** Each member contributes a fixed-width length prefix,
    then its relpath bytes, then a fixed 32-byte digest — so ``("a","b")`` and
    ``("ab","")`` can never collide (T-02-05-04).
  * **Completeness honesty (G1).** An errored/unreadable member (``member_hash is
    None``) folds a *domain-separated sentinel* — ``blake3`` in ``derive_key`` mode
    over the errno — that can never equal a real content hash, and flips
    ``incomplete=True``. The planner MUST refuse to treat an ``incomplete`` tree as
    a cross-drive dedup match until the errors resolve or are waived (T-02-05-03).

This module is pure: it reads no file and touches no DB. Members arrive with their
content hashes already computed by the single-touch capture pass (G2, D2-07); the
``tree_instances`` INSERT is wired through the single ``CatalogWriter`` in the
``capture`` verb (02-12).
"""

from __future__ import annotations

import os
import struct
from collections.abc import Iterable
from dataclasses import dataclass

import blake3

#: derive_key context for the unreadable-member sentinel. Fixed for v1; a real
#: content hash can never land in this domain-separated keyspace (Q-29, V6).
TREE_MEMBER_UNREADABLE_CTX = "diskarchiver tree-member-unreadable v1"

#: BLAKE3 digest width; both content hashes and the sentinel are exactly this wide,
#: which keeps the per-member framing fixed-width after the relpath.
_DIGEST_LEN = 32


@dataclass(frozen=True, slots=True)
class Member:
    """One member of a tree, with its content already hashed (single-touch, G2).

    ``member_hash`` is the 32-byte BLAKE3 digest of the member's bytes, or ``None``
    when the member could not be read (``errno`` then carries the OS error code).
    ``relpath`` is bundle-root-relative and ``/``-separated (NFC-normalized upstream).
    """

    relpath: str
    member_hash: bytes | None
    size: int
    mtime: str | None
    errno: int | None = None


@dataclass(frozen=True, slots=True)
class TreeHashResult:
    """The folded identity of a tree (mirrors the ``tree_instances`` columns)."""

    tree_hash: bytes
    member_count: int
    total_bytes: int
    max_mtime: str | None
    incomplete: bool


def unreadable_sentinel(errno: int | None) -> bytes:
    """Return the domain-separated 32-byte sentinel for an unreadable member.

    Computed via BLAKE3 ``derive_key`` over the errno (8-byte little-endian, ``0``
    when ``None``). Because it lives in a dedicated key-derivation context, it can
    never coincide with the plain-hash digest of any real member (Q-29, V6). A
    distinct errno yields a distinct sentinel, so a hard error and a partial error
    remain distinguishable.
    """
    code = 0 if errno is None else int(errno)
    errno_bytes = struct.pack("<q", code)
    return blake3.blake3(errno_bytes, derive_key_context=TREE_MEMBER_UNREADABLE_CTX).digest()


def compute_tree_hash(members: Iterable[Member]) -> TreeHashResult:
    """Fold ``members`` into a deterministic 32-byte Merkle ``tree_hash``.

    Members are sorted by ``os.fsencode(relpath)`` before folding, so the result is
    independent of input order. Each member contributes ``len(relpath_bytes)`` as an
    8-byte prefix, then the relpath bytes, then a fixed 32-byte digest — the member's
    content hash, or the :func:`unreadable_sentinel` when it errored. Any sentinel
    sets ``incomplete=True``. Errored members are still counted and their sizes still
    summed (``member_count`` / ``total_bytes`` reflect the whole unit).
    """
    ordered = sorted(members, key=lambda m: os.fsencode(m.relpath))
    hasher = blake3.blake3()
    total_bytes = 0
    max_mtime: str | None = None
    incomplete = False
    count = 0
    for member in ordered:
        count += 1
        total_bytes += member.size
        if member.mtime is not None and (max_mtime is None or member.mtime > max_mtime):
            max_mtime = member.mtime
        if member.member_hash is None:
            digest = unreadable_sentinel(member.errno)
            incomplete = True
        else:
            digest = member.member_hash
        rel_bytes = os.fsencode(member.relpath)
        hasher.update(struct.pack("<Q", len(rel_bytes)))
        hasher.update(rel_bytes)
        hasher.update(digest)
    return TreeHashResult(
        tree_hash=hasher.digest(),
        member_count=count,
        total_bytes=total_bytes,
        max_mtime=max_mtime,
        incomplete=incomplete,
    )
