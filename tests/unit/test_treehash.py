"""Merkle tree-hash correctness (Q-29, RESEARCH Pattern 4, SPEC §12.4).

The tree_hash is the cross-drive identity of an atomic multi-file unit (bundle /
container). It MUST be:

  * order-independent — identical structure yields a byte-identical hash no matter
    what order the members were supplied in (deterministic byte-lex sort);
  * unambiguously framed — ``("a","b")`` and ``("ab","")`` can never collide;
  * completeness-honest — an errored/unreadable member folds a *domain-separated*
    sentinel (never a real content hash) and flips ``incomplete=True`` so a partial
    tree can never be silently treated as a cross-drive dedup match (G1).

All fixtures are hand-built ``Member`` dataclasses: no OS, no DB.
"""

from __future__ import annotations

from diskarchiver.disposition import treehash
from diskarchiver.disposition.treehash import Member, compute_tree_hash

# A trio of distinct 32-byte content digests (byte i repeated 32×).
H_A = bytes([0xAA]) * 32
H_B = bytes([0xBB]) * 32
H_C = bytes([0xCC]) * 32


def _m(relpath: str, member_hash: bytes | None, size: int = 10, mtime: str | None = None,
       errno: int | None = None) -> Member:
    return Member(relpath=relpath, member_hash=member_hash, size=size, mtime=mtime, errno=errno)


def test_order_independent() -> None:
    members = [
        _m("b/2.jpg", H_B),
        _m("a/1.jpg", H_A),
        _m("c/3.jpg", H_C),
    ]
    forward = compute_tree_hash(members)
    reverse = compute_tree_hash(list(reversed(members)))
    assert forward.tree_hash == reverse.tree_hash
    assert len(forward.tree_hash) == 32


def test_relpath_change_changes_hash() -> None:
    base = compute_tree_hash([_m("a.jpg", H_A)]).tree_hash
    renamed = compute_tree_hash([_m("b.jpg", H_A)]).tree_hash
    assert base != renamed


def test_member_hash_change_changes_hash() -> None:
    base = compute_tree_hash([_m("a.jpg", H_A)]).tree_hash
    rehashed = compute_tree_hash([_m("a.jpg", H_B)]).tree_hash
    assert base != rehashed


def test_framing_no_collision() -> None:
    # ("a","b") vs ("ab","") must not collide under length-delimited framing.
    left = compute_tree_hash([_m("a", H_A), _m("b", H_B)]).tree_hash
    # simulate the ambiguous merge: relpath "ab" carrying one digest, then empty
    right = compute_tree_hash([_m("ab", H_A), _m("", H_B)]).tree_hash
    assert left != right


def test_errored_member_sets_incomplete_and_uses_sentinel() -> None:
    errored = compute_tree_hash([_m("gone.jpg", None, errno=13)])
    assert errored.incomplete is True
    # The folded value equals the domain-separated sentinel, never a content hash:
    # replacing the errored member's hash with the sentinel digest reproduces the tree.
    sentinel = treehash.unreadable_sentinel(13)
    reconstructed = compute_tree_hash([_m("gone.jpg", sentinel)])
    assert errored.tree_hash == reconstructed.tree_hash
    assert reconstructed.incomplete is False


def test_sentinel_never_equals_a_content_hash() -> None:
    # No plausible 32-byte content digest could equal the derive_key sentinel; assert
    # it is distinct from the all-zero and typical fixture digests at minimum.
    sentinel = treehash.unreadable_sentinel(2)
    assert len(sentinel) == 32
    assert sentinel not in (H_A, H_B, H_C, b"\x00" * 32)
    # Different errno → different sentinel (hard-vs-partial error distinguishable).
    assert treehash.unreadable_sentinel(2) != treehash.unreadable_sentinel(5)
    # None errno folds a stable 0-errno sentinel.
    assert treehash.unreadable_sentinel(None) == treehash.unreadable_sentinel(0)


def test_error_location_is_part_of_identity() -> None:
    # Two trees differing ONLY in whether one member is errored must diverge:
    # the errored member's relpath is still folded (as the sentinel).
    readable = compute_tree_hash([_m("a.jpg", H_A), _m("b.jpg", H_B)])
    one_errored = compute_tree_hash([_m("a.jpg", H_A), _m("b.jpg", None, errno=5)])
    assert readable.tree_hash != one_errored.tree_hash
    assert readable.incomplete is False
    assert one_errored.incomplete is True


def test_counts_bytes_and_mtime() -> None:
    result = compute_tree_hash([
        _m("a.jpg", H_A, size=100, mtime="2021-01-01T00:00:00Z"),
        _m("b.jpg", None, size=50, mtime="2023-06-15T12:00:00Z", errno=13),
        _m("c.jpg", H_C, size=25, mtime=None),
    ])
    assert result.member_count == 3  # errored member still counted
    assert result.total_bytes == 175  # errored member's size still summed
    assert result.max_mtime == "2023-06-15T12:00:00Z"  # lexicographic max, None-safe
    assert result.incomplete is True


def test_all_none_mtime_is_none() -> None:
    result = compute_tree_hash([_m("a.jpg", H_A, mtime=None)])
    assert result.max_mtime is None


def test_all_readable_is_complete() -> None:
    result = compute_tree_hash([_m("a.jpg", H_A), _m("b.jpg", H_B)])
    assert result.incomplete is False
