"""Container detection (FR-S8, OR-3).

A *container* — a zip/dmg/iso/mbox/PST/tar/7z/rar — is ingested whole in v1;
recursive hashing of its members is out of scope (OR-3). This module layers two
cheap decisions on top of the M0 ``kind=='archive'`` MIME signal
(:mod:`diskarchiver.scan.signals`), which the scan pipeline already turns into
``FLAG_CONTAINER`` (``1 << 3``, scan/walk.py:36):

  * :func:`zip_members` enumerates a zip's *central directory* — member names only,
    via stdlib :class:`zipfile.ZipFile`. The central directory is O(entries) and
    works on ZIP64 / encrypted archives; crucially **no member byte is extracted or
    decompressed**, so a zip-bomb cannot amplify the work (T-02-05-02). It returns
    ``None`` on a corrupt or unreadable archive rather than raising.
  * :func:`is_container` decides the ``container=true`` disposition without touching
    bytes: true for ``kind=='archive'``, for a ``flat_never_bundles`` suffix
    (bundle-ish single files such as ``.dmg``/``.ipa``/``.xip``), or for the OR-3
    whole-ingest families not always caught by MIME (``.mbox``/``.pst``/``.iso``).

Only the zip family is enumerated. tar/7z/rar/dmg/other are flagged container and
ingested whole — enumerating them would require a full scan (OR-3), so the caller
(``capture``, 02-12) never calls :func:`zip_members` for them. No source WRITE, no
DB: the central-directory open is read-only (NFR-1/DD-5).
"""

from __future__ import annotations

import zipfile

from diskarchiver.disposition.bundles import BundleConfig

#: OR-3 whole-ingest container families not reliably surfaced by magic-byte MIME.
#: (mail stores and disk images that ``derive_kind`` may not tag as "archive".)
_CONTAINER_SUFFIXES = frozenset({".mbox", ".pst", ".iso"})


def zip_members(path: str) -> list[str] | None:
    """Return a zip's member names from its central directory, or ``None``.

    Reads only the central directory (``ZipFile.infolist()``) — never extracts or
    decompresses a member, so the work is bounded by the entry count, not the
    uncompressed size (zip-bomb guard, T-02-05-02). Returns ``None`` on
    :class:`zipfile.BadZipFile` (corrupt/truncated/not-a-zip) or :class:`OSError`
    (missing/unreadable/is-a-directory); it never raises.
    """
    try:
        with zipfile.ZipFile(path) as archive:
            return [info.filename for info in archive.infolist()]
    except (zipfile.BadZipFile, OSError):
        return None


def is_container(kind: str | None, suffix: str, cfg: BundleConfig) -> bool:
    """Return whether an entry should carry the ``container=true`` disposition.

    True when the M0 ``kind`` is ``"archive"``, when ``suffix`` is a
    ``flat_never_bundles`` entry (a bundle-ish single file), or when ``suffix`` is an
    OR-3 whole-ingest family (``.mbox``/``.pst``/``.iso``). Suffix matching is
    case-insensitive.
    """
    if kind == "archive":
        return True
    normalized = suffix.lower()
    return normalized in cfg.flat_never or normalized in _CONTAINER_SUFFIXES
