"""Deterministic synthetic multi-drive corpus generator (Phase 2 / M1).

This is the canonical corpus the disposition / dedup / CAS integration plans
(02-04/05/14/15) consume. It produces, per drive, a *real on-disk source tree*
under a pytest tmp root plus the matching catalog ``files`` and ``objects``
rows, so a test can exercise both the filesystem-side classifier signals and
the catalog-side dedup views against one coherent corpus.

Design contract (stable — later plans import these names):

* :class:`GeneratedDrive` / :class:`GeneratedCatalog` are the returned
  descriptor; callers assert against them without re-deriving corpus facts.
* :func:`seed_drive` seeds one ``devices`` + ``drives`` + ``scans`` row exactly
  like the M0 benchmark harness (``test_throughput_bm._fresh_catalog``), so the
  scale generator can reuse it.
* :func:`generate_multi_drive` writes the trees and the catalog rows via the
  single fixture write connection using the canonical
  :data:`~diskarchiver.scan.pipeline.FILE_UPSERT_SQL` (same column order the
  real scan pipeline uses) — no second write connection, mirroring the
  single-writer discipline (Pattern 1).

Every path this module creates is rooted under the ``tmp_root`` it is handed;
it never touches a path outside that root and never opens a source path for
writing (NFR-1 / threat register T-02.3-01).

Determinism: content is fixed byte strings (per-drive material is tagged with
the drive slug), so the corpus — and therefore every derived BLAKE3 hash — is
byte-reproducible across runs.
"""

from __future__ import annotations

import pathlib
import sqlite3
from dataclasses import dataclass, field

import blake3

from diskarchiver.scan.pipeline import FILE_UPSERT_SQL

# A fixed wall-clock stamp for all seeded rows so the corpus is reproducible.
_TS = "2026-07-07T00:00:00Z"

# Content shared byte-for-byte across every generated drive. Identical bytes →
# identical BLAKE3 digest → a cross-drive duplicate in the objects/dedup views.
# Keyed by the relative path each shared file occupies inside every drive tree.
_SHARED_FILES: tuple[tuple[str, bytes], ...] = (
    ("photos/vacation-2011.jpg", b"JPEGDATA shared vacation photo bytes\n" * 8),
    ("docs/family-budget.pdf", b"%PDF-1.4 shared budget document bytes\n" * 8),
    ("music/first-dance.mp3", b"ID3 shared song payload bytes\n" * 8),
)


@dataclass(frozen=True)
class GeneratedDrive:
    """One synthetic drive: its source tree on disk + classification hints.

    ``junk_paths`` / ``backup_tree_root`` / ``buried_user_dir`` are drive-root
    -relative POSIX paths the disposition rules (02-04/05) assert against;
    ``object_hashes`` is every distinct content hash present on this drive.
    """

    drive_id: int
    slug: str
    source_root: pathlib.Path
    junk_paths: list[str]
    backup_tree_root: str
    buried_user_dir: str
    object_hashes: set[bytes]


@dataclass(frozen=True)
class GeneratedCatalog:
    """The whole generated corpus descriptor returned to callers."""

    drives: list[GeneratedDrive] = field(default_factory=list)
    cross_drive_dupe_hashes: set[bytes] = field(default_factory=set)
    tmp_root: pathlib.Path = pathlib.Path()


def _digest(content: bytes) -> bytes:
    """Real BLAKE3-256 digest of ``content`` (matches ``hasher.hash_file``)."""
    return blake3.blake3(content).digest()


def seed_drive(
    conn: sqlite3.Connection,
    *,
    slug: str,
    source_root: pathlib.Path,
    media_kind: str = "flash",
) -> tuple[int, int, int]:
    """Insert one ``devices`` + ``drives`` + ``scans`` row; return their ids.

    Mirrors ``test_throughput_bm._fresh_catalog``: a ``running`` scan is opened
    so ``files`` rows have a valid ``first_scan_id``/``scan_id`` FK. Uses
    parameterized SQL only (never string-interpolated) — the M0 convention.
    Returns ``(device_id, drive_id, scan_id)``.
    """
    device_id = conn.execute(
        "INSERT INTO devices (slug, physical_desc, created_at, updated_at) VALUES (?,?,?,?)",
        (f"{slug}-dev", f"synthetic device for {slug}", _TS, _TS),
    ).lastrowid
    drive_id = conn.execute(
        "INSERT INTO drives (device_id, slug, media_kind, created_at, updated_at) "
        "VALUES (?,?,?,?,?)",
        (device_id, slug, media_kind, _TS, _TS),
    ).lastrowid
    scan_id = conn.execute(
        "INSERT INTO scans (drive_id, started_at, status, tool_version) VALUES (?,?,?,?)",
        (drive_id, _TS, "running", "fixture"),
    ).lastrowid
    return int(device_id), int(drive_id), int(scan_id)


def _write(root: pathlib.Path, relpath: str, content: bytes) -> tuple[str, int, bytes]:
    """Write ``content`` at ``root/relpath`` (creating parents); return row facts.

    ``root`` is always a pytest tmp directory; ``relpath`` is drive-relative so
    the returned catalog ``path`` matches what a real scan would record.
    """
    target = root / relpath
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    return relpath, len(content), _digest(content)


def _drive_files(slug: str, root: pathlib.Path) -> tuple[list[tuple[str, int, bytes]], dict]:
    """Materialize one drive's tree on disk; return (file-facts, hint dict).

    Non-shared files embed ``slug`` in their bytes so they stay drive-unique —
    only ``_SHARED_FILES`` recur across drives, which keeps the cross-drive
    duplicate set exact and predictable.
    """
    tag = slug.encode()
    facts: list[tuple[str, int, bytes]] = []

    # (1) Content shared byte-for-byte across every drive → cross-drive dupes.
    for relpath, content in _SHARED_FILES:
        facts.append(_write(root, relpath, content))

    # (2) Per-drive unique files (slug-tagged content ⇒ unique hash).
    facts.append(_write(root, "docs/notes.txt", b"per-drive notes for " + tag + b"\n"))
    facts.append(_write(root, "photos/local-only.png", b"PNG local " + tag + b"\n" * 4))

    # (3) Junk tree (FR-S6 / D2-05): names are what matter; content is tagged so
    #     empty-file collisions never masquerade as cross-drive dupes. Includes an
    #     ``._x`` AppleDouble beside a real ``x`` (the sibling rule).
    junk_paths = [
        ".DS_Store",
        "Thumbs.db",
        "desktop.ini",
        "photos/._vacation-2011.jpg",  # AppleDouble beside the shared photo
    ]
    for jp in junk_paths:
        facts.append(_write(root, jp, b"junk " + tag + b" " + jp.encode() + b"\n"))

    # (4) OS / app-data tree (a browser-extension-id dir is the MetaMask id from D2-09).
    facts.append(_write(root, "Windows/System32/kernel32.dll", b"MZ os " + tag + b"\n"))
    facts.append(
        _write(
            root,
            "Library/Application Support/BrowserX/Extensions/"
            "nkbihfbeogaeaoehlefnkodbefgpgknn/000005.ldb",
            b"app-data " + tag + b"\n",
        )
    )

    # (5) Ad-hoc backup tree: a root holding ≥2 backup-root markers AND a buried
    #     user ``My Documents/`` with real files — the G-11 case: skipping the
    #     backup tree must never blanket-skip this user data.
    backup_root = "Backup of old PC"
    facts.append(_write(root, f"{backup_root}/.backup-manifest", b"backup marker 1 " + tag + b"\n"))
    facts.append(_write(root, f"{backup_root}/BACKUP_INFO.txt", b"backup marker 2 " + tag + b"\n"))
    facts.append(_write(root, f"{backup_root}/Windows/System32/user32.dll", b"os " + tag + b"\n"))
    buried = f"{backup_root}/My Documents"
    facts.append(_write(root, f"{buried}/resume.docx", b"user resume " + tag + b"\n"))
    facts.append(_write(root, f"{buried}/taxes-2019.pdf", b"%PDF user taxes " + tag + b"\n"))

    hints = {
        "junk_paths": junk_paths,
        "backup_tree_root": backup_root,
        "buried_user_dir": buried,
    }
    return facts, hints


def generate_multi_drive(
    conn: sqlite3.Connection,
    tmp_root: pathlib.Path,
    *,
    n_drives: int = 3,
) -> GeneratedCatalog:
    """Build ``n_drives`` synthetic drives on disk + their catalog rows.

    For each drive: seed device/drive/scan, materialize the tree under
    ``tmp_root/<slug>/``, and upsert its ``files`` rows via a single
    ``executemany(FILE_UPSERT_SQL, batch)`` on the fixture write connection
    (no second write connection — single-writer discipline). After all files
    are written, ``objects`` is populated from the distinct non-null hashes.

    Returns a :class:`GeneratedCatalog` whose ``cross_drive_dupe_hashes`` is
    computed directly from the produced rows, so it matches the catalog's
    ``GROUP BY hash HAVING COUNT(DISTINCT drive_id) > 1`` result exactly.
    """
    drives: list[GeneratedDrive] = []
    hash_to_drives: dict[bytes, set[int]] = {}

    for i in range(n_drives):
        slug = f"drive-{i:02d}"
        source_root = tmp_root / slug
        source_root.mkdir(parents=True, exist_ok=True)
        _device_id, drive_id, scan_id = seed_drive(conn, slug=slug, source_root=source_root)

        facts, hints = _drive_files(slug, source_root)
        batch: list[tuple] = []
        object_hashes: set[bytes] = set()
        for relpath, size, digest in facts:
            object_hashes.add(digest)
            hash_to_drives.setdefault(digest, set()).add(drive_id)
            # FILE_UPSERT_SQL column order (pipeline.py): drive_id, first_scan_id,
            # scan_id, path, path_raw, size, mtime, birthtime, hash, mime, kind,
            # exif, flags, error, excluded_reason.
            batch.append(
                (
                    drive_id,
                    scan_id,
                    scan_id,
                    relpath,
                    None,
                    size,
                    _TS,
                    _TS,
                    digest,
                    None,
                    None,
                    None,
                    0,
                    None,
                    None,
                )
            )
        conn.executemany(FILE_UPSERT_SQL, batch)

        drives.append(
            GeneratedDrive(
                drive_id=drive_id,
                slug=slug,
                source_root=source_root,
                junk_paths=hints["junk_paths"],
                backup_tree_root=hints["backup_tree_root"],
                buried_user_dir=hints["buried_user_dir"],
                object_hashes=object_hashes,
            )
        )

    # Populate objects from the distinct non-null file hashes (objects/tree_instances
    # come from migration 002 / dependency 02-01).
    conn.execute(
        "INSERT INTO objects(hash, size) "
        "SELECT DISTINCT hash, size FROM files WHERE hash IS NOT NULL "
        "ON CONFLICT(hash) DO NOTHING"
    )
    conn.commit()

    cross = {h for h, dset in hash_to_drives.items() if len(dset) > 1}
    return GeneratedCatalog(drives=drives, cross_drive_dupe_hashes=cross, tmp_root=tmp_root)
