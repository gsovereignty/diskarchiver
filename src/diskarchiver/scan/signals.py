"""Inline content-signal extraction (FR-S5).

Every signal here is captured in the *same read-only pass* that hashes a file, so
classification later never needs the source drive again (FR-S5, single-touch G2):

  * :func:`sniff_mime` — magic-byte MIME via ``puremagic`` on the bounded leading
    buffer already read for hashing (no re-open, extensions are not trusted, A2);
  * :func:`sniff_text_encoding` — a light UTF-8 / BOM / legacy-single-byte sniff
    for documents (chardet-free; enough to distinguish UTF-8 from Latin-1/CP1252);
  * :func:`derive_kind` — a coarse ``kind`` (image/video/audio/text/archive/
    document/other) from the MIME, falling back to a text/binary decision;
  * :class:`ExifBatch` — one long-lived ``exiftool -stay_open`` process (PyExifTool
    ``ExifToolHelper``) extracting selective EXIF/QuickTime tags for images/video,
    batched against a single process rather than a per-file spawn (Pitfall 7).

Security posture (Plan 01-05 threat register): MIME/encoding are sniffed from a
*bounded* leading buffer (T-05-02 DoS guard); EXIF is delegated to exiftool as an
external process over read-only inputs and stored as JSON text, never
interpolated into SQL (T-05-03 / V5).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import puremagic

#: Bytes read from the head of a file for MIME/encoding sniffing. puremagic reads
#: only a header (A2); a bounded buffer also caps work on huge/crafted inputs.
HEADER_SNIFF_BYTES = 8192

#: MIME types treated as whole-object *containers* (ingested whole in v1, OR-3).
_ARCHIVE_MIMES = frozenset(
    {
        "application/zip",
        "application/x-tar",
        "application/gzip",
        "application/x-gzip",
        "application/x-7z-compressed",
        "application/x-rar-compressed",
        "application/vnd.rar",
        "application/x-bzip2",
        "application/x-xz",
        "application/x-apple-diskimage",
    }
)

#: MIME types treated as documents.
_DOC_MIMES = frozenset(
    {
        "application/pdf",
        "application/msword",
        "application/rtf",
        "application/vnd.oasis.opendocument.text",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    }
)

#: Selective EXIF/QuickTime tags kept for classification (FR-S5): capture-time,
#: camera identity, GPS, dimensions, and the Apple Live-Photo pairing key.
_EXIF_TAGS = (
    "EXIF:DateTimeOriginal",
    "EXIF:CreateDate",
    "QuickTime:CreateDate",
    "EXIF:Make",
    "EXIF:Model",
    "EXIF:GPSLatitude",
    "EXIF:GPSLongitude",
    "EXIF:ImageWidth",
    "EXIF:ImageHeight",
    "File:ImageWidth",
    "File:ImageHeight",
    "QuickTime:ImageWidth",
    "QuickTime:ImageHeight",
    "MakerNotes:ContentIdentifier",
    "QuickTime:ContentIdentifier",
)

#: Short keys we surface in the stored EXIF JSON (dedup by the tag suffix).
_KEEP_KEYS = (
    "DateTimeOriginal",
    "CreateDate",
    "Make",
    "Model",
    "GPSLatitude",
    "GPSLongitude",
    "ImageWidth",
    "ImageHeight",
    "ContentIdentifier",
)


def sniff_mime(buffer: bytes, filename: str | None = None) -> str | None:
    """Return the magic-byte MIME type of ``buffer``, or None if unrecognized.

    Identification is by content, not extension (A2 / FR-S5). ``filename`` is an
    optional hint puremagic may use as a tie-breaker; it never overrides bytes.
    """
    if not buffer:
        return None
    try:
        mime = puremagic.from_string(buffer, mime=True, filename=filename)
    except (puremagic.PureError, ValueError):
        return None
    return mime or None


def sniff_text_encoding(buffer: bytes) -> str | None:
    """Return a coarse text encoding label, or None when ``buffer`` is not text.

    Distinguishes UTF-8 (incl. BOM) / UTF-16 (BOM) from a legacy single-byte
    document (CP1252, else Latin-1). A NUL byte marks the content as binary.
    """
    if not buffer:
        return None
    if buffer.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"
    if buffer.startswith((b"\xff\xfe", b"\xfe\xff")):
        return "utf-16"
    if b"\x00" in buffer:
        return None  # binary
    try:
        buffer.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        # Not valid UTF-8 → a legacy single-byte encoding. CP1252 is a superset of
        # Latin-1 over the printable range; fall back to latin-1 (never fails).
        try:
            buffer.decode("cp1252")
            return "cp1252"
        except UnicodeDecodeError:
            return "latin-1"


def derive_kind(mime: str | None, buffer: bytes = b"") -> str | None:
    """Map a MIME type (or a text/binary fallback) to a coarse ``kind``."""
    if mime:
        major = mime.split("/", 1)[0]
        if major in ("image", "video", "audio", "text"):
            return major
        if mime in _ARCHIVE_MIMES:
            return "archive"
        if mime in _DOC_MIMES:
            return "document"
        return "other"
    # No magic-byte hit: decide text vs binary from the buffer itself.
    return "text" if sniff_text_encoding(buffer) is not None else None


@dataclass
class ExifBatch:
    """One long-lived ``exiftool -stay_open`` process for selective EXIF (FR-S5).

    Reuses a single PyExifTool ``ExifToolHelper`` across every :meth:`extract`
    call — never a per-file ``subprocess`` spawn (Pitfall 7). Degrades gracefully:
    if exiftool cannot start (absent / broken), :attr:`available` is False and
    :meth:`extract` returns None (mirroring the SMART-``unavailable`` philosophy,
    G-13) so a missing binary never aborts a scan.

    Use as a context manager, or call :meth:`open` / :meth:`close` explicitly.
    """

    executable: str | None = None
    available: bool = field(default=False, init=False)
    _helper: Any = field(default=None, init=False, repr=False)

    def open(self) -> ExifBatch:
        try:
            import exiftool  # local import: keeps the module importable without it
        except ImportError:
            self.available = False
            return self
        try:
            self._helper = (
                exiftool.ExifToolHelper(executable=self.executable)
                if self.executable
                else exiftool.ExifToolHelper()
            )
            self._helper.run()  # start the persistent -stay_open process
            self.available = True
        except Exception:
            self._helper = None
            self.available = False
        return self

    def close(self) -> None:
        if self._helper is not None:
            try:
                self._helper.terminate()
            except Exception:
                pass
            self._helper = None
        self.available = False

    def __enter__(self) -> ExifBatch:
        return self.open()

    def __exit__(self, *exc: object) -> None:
        self.close()

    def extract(self, path: str) -> dict[str, Any] | None:
        """Return selective EXIF for ``path`` as a plain dict, or None.

        Requests only the :data:`_EXIF_TAGS` from the persistent process and
        keeps the :data:`_KEEP_KEYS` suffixes. Never raises on a malformed or
        unreadable file (T-05-02) — returns None instead.
        """
        if not self.available or self._helper is None:
            return None
        try:
            rows = self._helper.get_tags([path], tags=list(_EXIF_TAGS))
        except Exception:
            return None
        if not rows:
            return None
        result: dict[str, Any] = {}
        for tag, value in rows[0].items():
            short = tag.split(":", 1)[-1]
            if short in _KEEP_KEYS and short not in result and value not in (None, ""):
                result[short] = value
        return result or None
