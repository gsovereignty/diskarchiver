"""Unit tests for the CAS write-path-verified atomic object store (FR-I1/FR-I4/D2-15).

Proves the two publish entrypoints share one verify-and-publish core:
  * ``stage_object`` copies a source file, re-hashes the destination temp, and
    publishes only on a match.
  * ``finalize_published_temp`` publishes a caller-written temp with NO source
    copy (the §11.2.4 single-read contract), with the same verify + never-stage-
    known + IntegrityError guarantees.
"""

from __future__ import annotations

import glob
import os
from pathlib import Path

import blake3
import pytest

from diskarchiver.cas import store


def _digest(content: bytes) -> bytes:
    return blake3.blake3(content).digest()


def _staging(cas_dest: Path) -> str:
    return os.fspath(cas_dest / "staging")


def _tmps_in_shard(staging_root: str, digest: bytes) -> list[str]:
    shard = os.path.dirname(store.cas_object_path(staging_root, digest))
    return glob.glob(os.path.join(shard, ".tmp-*"))


def test_stage_object_publishes_and_rehashes_equal(cas_dest):
    staging_root = _staging(cas_dest)
    content = b"hello cas world\n" * 200
    digest = _digest(content)
    src = cas_dest / "src.bin"
    src.write_bytes(content)

    result = store.stage_object(os.fspath(src), staging_root, digest)

    assert result.published is True
    assert result.already_known is False
    assert result.hash == digest
    assert result.size == len(content)
    final = store.cas_object_path(staging_root, digest)
    assert os.path.exists(final)
    # published bytes re-hash equal to the expected digest
    assert _digest(Path(final).read_bytes()) == digest
    # no residual temp
    assert _tmps_in_shard(staging_root, digest) == []


def test_stage_object_never_writes_to_source(cas_dest):
    # NFR-1/DD-5 runtime proof for the sanctioned destination-writer: the store
    # copies FROM the source into the destination CAS and never mutates the source.
    staging_root = _staging(cas_dest)
    content = b"immutable source bytes\n" * 128
    digest = _digest(content)
    src = cas_dest / "src.bin"
    src.write_bytes(content)
    before = os.stat(src)

    store.stage_object(os.fspath(src), staging_root, digest)

    after = os.stat(src)
    assert (before.st_ino, before.st_mtime_ns, before.st_size) == (
        after.st_ino,
        after.st_mtime_ns,
        after.st_size,
    )
    assert Path(src).read_bytes() == content


def test_stage_object_never_stage_known_does_not_rewrite(cas_dest):
    staging_root = _staging(cas_dest)
    content = b"already known bytes\n" * 64
    digest = _digest(content)
    src = cas_dest / "src.bin"
    src.write_bytes(content)

    store.stage_object(os.fspath(src), staging_root, digest)
    final = store.cas_object_path(staging_root, digest)
    st1 = os.stat(final)

    result2 = store.stage_object(os.fspath(src), staging_root, digest)

    assert result2.already_known is True
    assert result2.published is False
    st2 = os.stat(final)
    # never-stage-known: no re-copy, so inode + mtime are unchanged
    assert (st1.st_ino, st1.st_mtime_ns) == (st2.st_ino, st2.st_mtime_ns)


def test_stage_object_integrity_error_leaves_no_final_no_temp(cas_dest):
    staging_root = _staging(cas_dest)
    content = b"corruptible bytes\n" * 32
    digest = _digest(content)
    src = cas_dest / "src.bin"
    src.write_bytes(content)

    def corrupting(path, size):  # noqa: ARG001 — fault-injection seam
        return b"\x00" * 32

    with pytest.raises(store.IntegrityError) as exc:
        store.stage_object(os.fspath(src), staging_root, digest, hash_fn=corrupting)

    # V7: the error carries hex digests only, never bytes
    assert exc.value.expected_hex == digest.hex()
    final = store.cas_object_path(staging_root, digest)
    assert not os.path.exists(final)
    assert _tmps_in_shard(staging_root, digest) == []


def test_cas_object_path_shards_on_first_two_hex_chars(cas_dest):
    staging_root = _staging(cas_dest)
    digest = bytes.fromhex("ab" + "cd" * 31)
    path = store.cas_object_path(staging_root, digest)
    assert path == os.path.join(staging_root, "objects", "ab", digest.hex())


def test_is_staged_reflects_on_disk_presence(cas_dest):
    staging_root = _staging(cas_dest)
    content = b"presence check\n" * 10
    digest = _digest(content)
    src = cas_dest / "src.bin"
    src.write_bytes(content)

    assert store.is_staged(staging_root, digest) is False
    store.stage_object(os.fspath(src), staging_root, digest)
    assert store.is_staged(staging_root, digest) is True


def test_finalize_published_temp_publishes_without_source(cas_dest):
    staging_root = _staging(cas_dest)
    content = b"single-read capture temp\n" * 40
    digest = _digest(content)
    final = store.cas_object_path(staging_root, digest)
    os.makedirs(os.path.dirname(final), exist_ok=True)
    # the CALLER (capture's single source read) already wrote the temp in the shard
    tmp = os.path.join(os.path.dirname(final), ".tmp-precaptured")
    Path(tmp).write_bytes(content)

    result = store.finalize_published_temp(tmp, staging_root, digest)

    assert result.published is True
    assert result.already_known is False
    assert os.path.exists(final)
    assert not os.path.exists(tmp)  # temp consumed by the atomic publish
    assert _digest(Path(final).read_bytes()) == digest


def test_finalize_published_temp_integrity_error_unlinks_temp(cas_dest):
    staging_root = _staging(cas_dest)
    content = b"capture temp gone bad\n" * 40
    digest = _digest(content)
    final = store.cas_object_path(staging_root, digest)
    os.makedirs(os.path.dirname(final), exist_ok=True)
    tmp = os.path.join(os.path.dirname(final), ".tmp-corrupt")
    Path(tmp).write_bytes(content)

    def corrupting(path, size):  # noqa: ARG001 — fault-injection seam
        return b"\xff" * 32

    with pytest.raises(store.IntegrityError):
        store.finalize_published_temp(tmp, staging_root, digest, hash_fn=corrupting)

    assert not os.path.exists(final)
    assert not os.path.exists(tmp)  # partial temp unlinked, never published


def test_finalize_published_temp_never_stage_known_unlinks_caller_temp(cas_dest):
    staging_root = _staging(cas_dest)
    content = b"redundant capture\n" * 40
    digest = _digest(content)
    src = cas_dest / "src.bin"
    src.write_bytes(content)
    # publish it once so the final already exists
    store.stage_object(os.fspath(src), staging_root, digest)
    final = store.cas_object_path(staging_root, digest)
    st1 = os.stat(final)

    # a redundant caller temp for the same content
    tmp = os.path.join(os.path.dirname(final), ".tmp-redundant")
    Path(tmp).write_bytes(content)

    result = store.finalize_published_temp(tmp, staging_root, digest)

    assert result.already_known is True
    assert result.published is False
    assert not os.path.exists(tmp)  # redundant temp discarded
    st2 = os.stat(final)
    assert (st1.st_ino, st1.st_mtime_ns) == (st2.st_ino, st2.st_mtime_ns)
