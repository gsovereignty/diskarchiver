"""FR-C3 bounded placement-excerpt read from the CAS (03-05 Task 3).

Tier-2 PLACEMENT needs a small content signal beyond metadata. :func:`read_excerpt`
reads the first N KB of an object's bytes — where ``N = config [classify]
.placement_excerpt_kb`` (pilot-tunable, RESEARCH Q-8: ~4 KB is the plateau knee,
NEVER pinned as final) — via :func:`diskarchiver.cas.store.cas_object_path`. It
reads the CAS ONLY: it derives the path from the digest + the destination staging
root, never from a source path, and opens nothing else (NFR-1/FR-P5/DD-2). The
disposition stage does NOT call this (metadata-only, DD-2).

A missing destination (FR-I5 index-only mode) or an object not yet in the CAS
yields an empty excerpt rather than an error — placement then leans on metadata
alone, and the object is re-excerpted once it is staged.
"""

from __future__ import annotations

import os

from diskarchiver.cas.store import cas_object_path

#: Default placement excerpt size (KB). Pilot-tunable (Q-8) — a conservative
#: starting point, explicitly NOT a final pinned value.
DEFAULT_PLACEMENT_EXCERPT_KB = 4


def _staging_root(cfg) -> str | None:
    """Return the CAS staging root under the configured destination, or ``None``.

    Mirrors ``commands/capture.py``: ``<destination>/staging``. ``None`` when no
    destination is configured (index-only mode) — the caller reads no excerpt.
    """
    destination = getattr(cfg, "destination", None)
    if not destination:
        return None
    return os.path.join(os.path.abspath(destination), "staging")


def read_excerpt(cfg, digest: bytes) -> str:
    """Return at most N KB of text from the CAS object ``digest`` (FR-C3).

    ``N`` comes from ``cfg.classify['placement_excerpt_kb']`` (pilot-tunable,
    Q-8). Reads ONLY ``cas_object_path(staging_root, digest)`` — never a source
    drive — and never more than N KB. Returns ``""`` when no destination is
    configured or the object is not (yet) in the CAS. Bytes are decoded as UTF-8
    with replacement (the excerpt is a model signal, not a fidelity copy).
    """
    staging_root = _staging_root(cfg)
    if staging_root is None:
        return ""
    kb = int((getattr(cfg, "classify", None) or {}).get(
        "placement_excerpt_kb", DEFAULT_PLACEMENT_EXCERPT_KB
    ))
    limit = kb * 1024
    path = cas_object_path(staging_root, digest)
    try:
        with open(path, "rb") as fh:
            data = fh.read(limit)  # never reads more than N KB
    except OSError:
        return ""
    return data.decode("utf-8", errors="replace")
