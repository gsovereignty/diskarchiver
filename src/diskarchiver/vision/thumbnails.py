"""FR-S10 thumbnail sidecars from CAS bytes (03-08 Task 1 — the vision slice).

:func:`make_thumbnail` reads an object's bytes from the CAS (``cas_object_path``)
— NEVER a source drive (NFR-1/FR-P5/DD-2) — extracts a small (~10–30 KB) preview,
and writes it as a sidecar under the destination ``staging/thumbs/`` tree via the
sanctioned method-style open idiom (the static no-source-write audit permits
``Path(p).open("wb")`` but rejects the builtin write-mode ``open`` /
``write_bytes`` / ``write_text``). On success it flips ``objects.thumb`` to 1
through the single :class:`~diskarchiver.catalog.writer.CatalogWriter`.

Extraction is a "cheap first" ladder (RESEARCH OR-5 / Don't-Hand-Roll thumbnail
row): an embedded EXIF preview via ``exiftool -b -ThumbnailImage/-PreviewImage``
(near-free where present), then a ``sips`` full-decode (macOS, behind the Platform
convention — preferred over adding Pillow), then an ``ffmpeg`` ``-ss``-before-``-i``
keyframe for video. Each rung is optional: a missing binary or a non-producing
rung is a clean skip, never an error — the default pipeline returns ``None`` and
``make_thumbnail`` reports ``False`` (the object simply gets no thumbnail).

The extractor is an INJECTABLE seam (``extractor=``) mirroring the CAS ``hash_fn``
seam, so the CAS-read/destination-write contract is unit-testable with no external
binary. The whole path is gated behind ``[vision].enabled`` (default off, D3-08):
with vision disabled it is a pure no-op and the rest of Phase 3 is unaffected.
"""

from __future__ import annotations

import os
import subprocess
import uuid
from collections.abc import Callable
from pathlib import Path

from diskarchiver.cas.store import cas_object_path

#: An extractor maps a CAS object path to thumbnail bytes (or ``None`` when it
#: cannot / will not produce one). Injectable for tests (the CAS ``hash_fn`` seam).
ThumbnailExtractor = Callable[[str], "bytes | None"]

#: Sidecar tree under the destination staging root (FR-S10). Sharded like the CAS
#: objects tree so a bucket never accumulates millions of entries.
_THUMBS_DIRNAME = "thumbs"

#: The single-writer UPDATE that records thumbnail presence (schema_m1 objects.thumb).
_THUMB_FLAG_SQL = "UPDATE objects SET thumb=1 WHERE hash=?"

#: Bounded wall-clock for any single extractor subprocess (a stuck decode must
#: never hang the run — NFR-2 interruption-tolerance in spirit).
_EXTRACT_TIMEOUT_S = 30


def vision_enabled(cfg) -> bool:
    """Return whether the D3-08 vision slice is turned on (``[vision].enabled``).

    Default (empty ``[vision]`` table) is OFF, so the slice is inert and fully
    separable unless the user explicitly opts in.
    """
    vision_cfg = getattr(cfg, "vision", None) or {}
    return bool(vision_cfg.get("enabled", False))


def _staging_root(cfg) -> str | None:
    """Return ``<destination>/staging`` (mirrors ``classify.excerpt``), or ``None``.

    ``None`` when no destination is configured (FR-I5 index-only mode) — there is
    then no CAS to read and no destination sidecar tree to write.
    """
    destination = getattr(cfg, "destination", None)
    if not destination:
        return None
    return os.path.join(os.path.abspath(destination), "staging")


def thumbs_root(staging_root: str) -> str:
    """Return the sidecar tree root ``staging/thumbs``."""
    return os.path.join(staging_root, _THUMBS_DIRNAME)


def thumb_sidecar_path(staging_root: str, digest: bytes) -> str:
    """Return the sharded sidecar path ``staging/thumbs/<hex[:2]>/<hex>.jpg``."""
    hexdigest = digest.hex()
    return os.path.join(thumbs_root(staging_root), hexdigest[:2], f"{hexdigest}.jpg")


def _run_capture(argv: list[str]) -> bytes | None:
    """Run ``argv`` and return non-empty stdout bytes, or ``None`` on any failure.

    A missing binary (``FileNotFoundError``), a non-zero exit, a timeout, or empty
    output all collapse to ``None`` — the rung simply did not produce a thumbnail.
    """
    try:
        proc = subprocess.run(  # noqa: S603 — fixed argv, no shell, no user input in argv[0]
            argv,
            capture_output=True,
            timeout=_EXTRACT_TIMEOUT_S,
            check=False,
        )
    except (FileNotFoundError, OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0 or not proc.stdout:
        return None
    return proc.stdout


def _sips_decode(src_path: str, staging_root: str) -> bytes | None:
    """Full-decode a raster to a small JPEG via ``sips`` (macOS), returning bytes.

    ``sips`` writes to a file, not stdout, so it emits into a temp UNDER the
    destination thumbs tree (never a source path), which is then read back
    read-only and unlinked. The subprocess write is not a Python write-open, so
    the static no-source-write audit is unaffected; the temp read is read-mode.
    """
    tmp_dir = thumbs_root(staging_root)
    os.makedirs(tmp_dir, exist_ok=True)
    tmp = os.path.join(tmp_dir, f".tmp-sips-{uuid.uuid4().hex}.jpg")
    argv = ["sips", "-Z", "512", "-s", "format", "jpeg", src_path, "--out", tmp]
    try:
        proc = subprocess.run(  # noqa: S603 — fixed argv, no shell
            argv, capture_output=True, timeout=_EXTRACT_TIMEOUT_S, check=False
        )
        if proc.returncode != 0 or not os.path.exists(tmp):
            return None
        with open(tmp, "rb") as fh:  # read-mode: destination temp, never a source
            data = fh.read()
        return data or None
    except (FileNotFoundError, OSError, subprocess.SubprocessError):
        return None
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def default_extractor(staging_root: str) -> ThumbnailExtractor:
    """Build the cheap-first extractor ladder bound to ``staging_root``.

    Tries, in cost order: an embedded EXIF preview (exiftool, near-free), then a
    ``sips`` raster full-decode, then an ``ffmpeg`` keyframe for video. Returns the
    first non-empty result; ``None`` when no rung produces one (a clean skip).
    """

    def extract(src_path: str) -> bytes | None:
        # 1. Embedded preview (cheap): most camera JPEGs carry a thumbnail.
        for tag in ("-ThumbnailImage", "-PreviewImage"):
            data = _run_capture(["exiftool", "-b", tag, src_path])
            if data:
                return data
        # 2. Raster full-decode via sips (macOS).
        data = _sips_decode(src_path, staging_root)
        if data:
            return data
        # 3. Video keyframe: -ss BEFORE -i seeks cheaply to the first frame.
        return _run_capture(
            ["ffmpeg", "-nostdin", "-ss", "0", "-i", src_path,
             "-frames:v", "1", "-f", "mjpeg", "pipe:1"]
        )

    return extract


def make_thumbnail(
    cfg,
    conn,
    writer,
    digest: bytes,
    *,
    extractor: ThumbnailExtractor | None = None,
) -> bool:
    """Generate a thumbnail sidecar for CAS object ``digest`` (FR-S10).

    Reads ONLY ``cas_object_path(staging_root, digest)`` (never a source drive),
    writes a ``staging/thumbs/...`` sidecar via the method-style open idiom, and
    sets ``objects.thumb=1`` through the single ``writer`` on success. Returns
    ``True`` when a sidecar was written, ``False`` on any clean no-op:

      * ``[vision].enabled`` is off (D3-08 separability — the slice is inert),
      * no destination is configured (index-only mode),
      * the object is not (yet) in the CAS,
      * the extractor produced no thumbnail (e.g. no binary / unsupported type).

    Never raises for a missing binary or an undecodable object — a thumbnail is a
    best-effort routing aid, not a correctness requirement.
    """
    if not vision_enabled(cfg):
        return False
    staging_root = _staging_root(cfg)
    if staging_root is None:
        return False
    src = cas_object_path(staging_root, digest)
    if not os.path.exists(src):
        return False

    extract = extractor if extractor is not None else default_extractor(staging_root)
    thumb = extract(src)
    if not thumb:
        return False

    sidecar = thumb_sidecar_path(staging_root, digest)
    os.makedirs(os.path.dirname(sidecar), exist_ok=True)
    # Sanctioned NFR-1 destination-write idiom (method-style open under the
    # destination; the static audit rejects builtin write-open / write_bytes).
    with Path(sidecar).open("wb") as fh:
        fh.write(thumb)
        fh.flush()

    # Record presence through the ONE writer thread (single-writer discipline).
    writer.submit(_THUMB_FLAG_SQL, [(digest,)])
    return True
