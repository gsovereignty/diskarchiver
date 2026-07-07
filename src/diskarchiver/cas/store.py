"""Content-addressed staging (CAS) write-path-verified atomic object store.

FR-I1/FR-I4/D2-15: an object enters the CAS only after its bytes are re-hashed
FROM THE DESTINATION and match the expected BLAKE3-256 digest, then published via
same-filesystem atomic rename. A partial/torn/corrupt object is NEVER published
and is NEVER recordable as ``staged`` — a crash leaves at most a recoverable
``.tmp-*`` sibling, never a partial-final.

Two publish entrypoints share one verify-and-publish core:

* :func:`stage_object` opens and copies a source file into a temp, then
  verifies+publishes (used by the separate ``ingest`` pass, 02-13).
* :func:`finalize_published_temp` publishes a temp the CALLER already wrote from
  its own single source read (used by the fused ``capture`` pass, 02-12). It
  performs NO source copy — it only fsyncs, re-hashes the destination temp, and
  publishes — so the §11.2.4 "one read-open per regular file" contract
  (G2/D2-10/D2-12) is deliverable without re-reading the source.

Neither entrypoint opens a source path for writing (NFR-1/DD-5), and neither opens
a DB connection: the caller records ``objects.state='staged'`` through the single
:class:`~diskarchiver.catalog.writer.CatalogWriter` strictly AFTER a successful
publish.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Callable
from dataclasses import dataclass

from diskarchiver.scan import hasher

#: Fault-injection seam (mirrors ``scan/pipeline.py`` ``hash_fn``): a callable
#: ``(path, size) -> bytes`` returning the BLAKE3-256 digest of ``path``.
HashFn = Callable[..., bytes]

#: Byte-copy chunk for the source→temp copy in :func:`stage_object`.
_COPY_CHUNK_BYTES = 1024 * 1024


class IntegrityError(Exception):
    """A CAS temp re-hashed to something other than ``expected_hash``.

    Raised ONLY on a re-hash-from-destination mismatch. Carries the expected and
    actual hex digests — never the file bytes (V7: logs/errors carry hex + path
    only, never content).
    """

    def __init__(self, expected: bytes, actual: bytes) -> None:
        self.expected_hex = expected.hex()
        self.actual_hex = actual.hex()
        super().__init__(
            f"CAS re-hash mismatch: expected {self.expected_hex}, got {self.actual_hex}"
        )


@dataclass(frozen=True)
class StageResult:
    """Outcome of a publish attempt.

    ``published`` is True when this call wrote the final object; ``already_known``
    is True when never-stage-known short-circuited an object already present. The
    caller records ``objects.state='staged'`` iff ``published or already_known``.
    """

    hash: bytes
    size: int
    already_known: bool
    published: bool


def cas_object_path(staging_root: str, digest: bytes) -> str:
    """Return the sharded CAS path ``staging/objects/<hex[:2]>/<hex>`` (lowercase)."""
    hexdigest = digest.hex()
    return os.path.join(staging_root, "objects", hexdigest[:2], hexdigest)


def is_staged(staging_root: str, digest: bytes) -> bool:
    """On-disk presence check backing never-stage-known (§11.2.1)."""
    return os.path.exists(cas_object_path(staging_root, digest))


def _copy(src_path: str, out) -> None:
    """Copy ``src_path`` bytes into the open temp ``out``.

    Opens the source READ-ONLY (NFR-1/DD-5) — the store never writes to a source
    drive. Module-level so the kill-9 chaos control can wrap it with a per-chunk
    sleep to widen the crash window deterministically.
    """
    with open(src_path, "rb") as src:
        while True:
            chunk = src.read(_COPY_CHUNK_BYTES)
            if not chunk:
                break
            out.write(chunk)


def _verify_and_publish(
    tmp: str, staging_root: str, expected_hash: bytes, *, hash_fn: HashFn
) -> StageResult:
    """Shared verify-and-publish core for BOTH entrypoints (FR-I1/FR-I4).

    (a) fsync the temp for durability; (b) re-hash the destination temp; (c) on a
    mismatch, unlink the temp and raise :class:`IntegrityError` — a partial/torn/
    corrupt object is NEVER published; (d) ``os.replace`` the temp onto the final
    sharded path — an atomic same-filesystem rename, so a crash leaves the temp OR
    the final, never a partial-final.
    """
    size = os.path.getsize(tmp)
    fd = os.open(tmp, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)

    actual = hash_fn(tmp, size)
    if actual != expected_hash:
        os.unlink(tmp)
        raise IntegrityError(expected_hash, actual)

    final = cas_object_path(staging_root, expected_hash)
    os.replace(tmp, final)
    return StageResult(hash=expected_hash, size=size, already_known=False, published=True)


def stage_object(
    src_path: str,
    staging_root: str,
    expected_hash: bytes,
    *,
    hash_fn: HashFn = hasher.hash_file,
) -> StageResult:
    """Copy a source file into the CAS and publish it after a passing re-hash.

    Never-stage-known: if the final object already exists, returns
    ``already_known=True`` with NO copy and NO re-hash (§11.2.1). Otherwise copies
    ``src_path`` into a ``.tmp-*`` sibling IN THE FINAL SHARD DIR (so publish is a
    same-filesystem atomic rename, FR-I4) and delegates to
    :func:`_verify_and_publish`. Opens ``src_path`` read-only only (NFR-1/DD-5);
    opens no DB connection — the caller records ``objects.state='staged'`` after a
    successful publish. Used by the separate ``ingest`` pass (02-13).
    """
    final = cas_object_path(staging_root, expected_hash)
    if os.path.exists(final):
        return StageResult(
            hash=expected_hash,
            size=os.path.getsize(final),
            already_known=True,
            published=False,
        )
    final_dir = os.path.dirname(final)
    os.makedirs(final_dir, exist_ok=True)
    tmp = os.path.join(final_dir, f".tmp-{uuid.uuid4().hex}")
    with open(tmp, "wb") as out:
        _copy(src_path, out)
        out.flush()
        os.fsync(out.fileno())
    return _verify_and_publish(tmp, staging_root, expected_hash, hash_fn=hash_fn)


def finalize_published_temp(
    tmp_path: str,
    staging_root: str,
    expected_hash: bytes,
    *,
    hash_fn: HashFn = hasher.hash_file,
) -> StageResult:
    """Publish a temp the CALLER already wrote — NO source copy (§11.2.4).

    The fused ``capture`` pass (02-12) writes ``tmp_path`` during its single source
    read (a ``.tmp-*`` file it created inside the CAS shard dir). This function
    opens NO source and copies nothing: it runs the identical verify-and-publish
    core on the pre-written temp, so the source is never re-opened and the
    "one read-open per regular file" contract (G2/D2-10/D2-12) holds.

    ``tmp_path`` MUST already live in the CAS final shard dir (same filesystem) so
    the publish rename is atomic. Never-stage-known: if the final already exists,
    unlinks the redundant caller temp and returns ``already_known=True`` (§11.2.1).
    On a re-hash mismatch, raises :class:`IntegrityError` and unlinks the temp —
    the partial is never published.
    """
    final = cas_object_path(staging_root, expected_hash)
    if os.path.exists(final):
        # never-stage-known: discard the redundant caller temp, no re-hash.
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        return StageResult(
            hash=expected_hash,
            size=os.path.getsize(final),
            already_known=True,
            published=False,
        )
    os.makedirs(os.path.dirname(final), exist_ok=True)
    return _verify_and_publish(tmp_path, staging_root, expected_hash, hash_fn=hash_fn)
