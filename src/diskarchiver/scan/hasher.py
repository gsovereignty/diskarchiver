"""BLAKE3-256 content hashing (FR-S2, B5/Q-26).

``hash_file`` memory-maps the file and hashes its full content with no shortcuts
(FR-S2). Files at or above the configured cutoff use BLAKE3's multithreaded
(Rayon) path (``max_threads=AUTO``); smaller files stay single-threaded, matching
``b3sum`` behavior. The GIL is released during hashing, so many files hash in
true parallel from a ``ThreadPoolExecutor`` (§11.1). The result is a 32-byte
digest stored as a BLOB.
"""

from __future__ import annotations

import os

import blake3

#: §11.1 default multithread cutoff. B1/Q-6 notes the real crossover is likely
#: lower (256 KiB–1 MiB); this is validated/retuned against real drives in-phase.
DEFAULT_MULTITHREAD_CUTOFF_BYTES = 8 * 1024 * 1024

# BLAKE3's "pick a sensible thread count" sentinel (a class attribute on the
# hasher type, value -1 in blake3 1.x).
_AUTO = blake3.blake3.AUTO


def hash_file(
    path: str | os.PathLike[str],
    size: int,
    cutoff_bytes: int = DEFAULT_MULTITHREAD_CUTOFF_BYTES,
) -> bytes:
    """Return the BLAKE3-256 digest (32 bytes) of the file at ``path``.

    Never opens the path for writing — memory-mapped read only (NFR-1). ``size``
    selects the threading strategy (multithread at/above ``cutoff_bytes``).
    """
    max_threads = _AUTO if size >= cutoff_bytes else 1
    hasher = blake3.blake3(max_threads=max_threads)
    hasher.update_mmap(os.fspath(path))
    return hasher.digest()
