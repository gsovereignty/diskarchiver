"""Deterministic synthetic *M1-catalog* factory (Phase 3 / M2).

Where :mod:`multi_drive` builds a real on-disk source tree plus its catalog
rows for the disposition/dedup/CAS integration tests, this factory builds a
purely **catalog-side** corpus: it opens a fully-migrated catalog and populates
``objects`` / ``files`` / ``tree_instances`` / ``classifications`` directly, so
the whole Phase-3 Tier-1 placement and ``llm/`` machinery is unit-testable with
**no real model and no real drive** (RESEARCH Wave 0).

The corpus deliberately models the M1 shape every Nyquist unit test asserts
against (coverage, tree-verdict, FR-Q4 provenance, idempotency), including the
two D3-04 forced-override populations that the Tier-2 LLM must never see:

* an ``objects.sensitive = 1`` object (FR-S11 force-keep), and
* a ``tree_instances`` row with ``kind = 'backup:time-machine'`` plus a member
  file (FR-C10 force-keep).

It also exercises keep-dominance / FR-Q4 provenance: several objects are sighted
on more than one drive, and parent directory names (``finance/``, ``invoices/``,
``photos/``) recur across sightings so a provenance aggregation has repeated
signal to rank.

**Determinism:** every hash is a real BLAKE3-256 digest of a fixed label, every
size is a constant, and all timestamps use :data:`_TS` — so the corpus (and the
exact row counts derived from it) is byte-reproducible across runs. Downstream
unit tests can therefore assert exact counts.

Every write stays inside the caller-supplied catalog path; nothing outside is
touched (threat register T-02.3-01).
"""

from __future__ import annotations

import os
import sqlite3

import blake3

from diskarchiver.catalog import db, migrations
from diskarchiver.scan.pipeline import FILE_UPSERT_SQL

#: A single fixed wall-clock stamp for every seeded row (reproducibility).
_TS = "2026-07-07T00:00:00Z"

# ── object corpus ─────────────────────────────────────────────────────────────
# (label, size_bytes, kind, sensitive) — ``label`` is hashed to a real 32-byte
# BLAKE3 digest, so distinct labels ⇒ distinct object hashes. ``kind`` names the
# categories.toml extension→kind bucket the object belongs to: some hit a Tier-1
# tier1_category_map destination (image_raw → memories/photos, email →
# correspondence, executables_installers → library/software), others fall through
# to the Tier-2 remainder (docs_office, archives → "").
_OBJECTS: tuple[tuple[str, int, str, int], ...] = (
    ("photo-canon-raw", 4_500_000, "image_raw", 0),           # Tier-1 → memories/photos
    ("photo-nikon-raw", 5_200_000, "image_raw", 0),           # Tier-1 → memories/photos
    ("family-mailbox", 1_200_000, "email", 0),                # Tier-1 → correspondence
    ("installer-setup", 8_800_000, "executables_installers", 0),  # Tier-1 → library/software
    ("quarterly-report", 240_000, "docs_office", 0),          # Tier-2 remainder
    ("household-budget", 96_000, "docs_office", 0),           # Tier-2 remainder
    ("old-backup-zip", 12_000_000, "archives", 0),            # Tier-2 remainder (container triage)
    ("scanned-passport", 180_000, "image_raster", 1),         # SENSITIVE (FR-S11 force-keep)
    ("birthday-clip", 30_000_000, "video", 0),
    ("first-dance-song", 6_400_000, "audio", 0),
    ("appliance-manual", 320_000, "docs_text_pdf_ebook", 0),
    ("project-readme", 4_096, "code", 0),
    ("tm-member-doc", 64_000, "docs_text_pdf_ebook", 0),      # Time Machine member (FR-C10)
    ("finder-dsstore", 6_148, "junk", 0),                     # M1-classified junk
)

# ── file sightings ────────────────────────────────────────────────────────────
# (object_label, drive_no, drive_relative_path). drive_no ∈ {1, 2}. Objects sighted
# on both drives are cross-drive duplicates; recurring parent dirs (finance/,
# invoices/, photos/) give FR-Q4 provenance repeated signal to rank.
_SIGHTINGS: tuple[tuple[str, int, str], ...] = (
    ("photo-canon-raw", 1, "photos/IMG_0001.dng"),
    ("photo-canon-raw", 2, "backup/photos/IMG_0001.dng"),     # cross-drive duplicate
    ("photo-nikon-raw", 1, "photos/IMG_0002.nef"),
    ("family-mailbox", 1, "correspondence/family.mbox"),
    ("installer-setup", 2, "software/setup.exe"),
    ("quarterly-report", 1, "finance/quarterly-report.docx"),
    ("quarterly-report", 2, "finance/quarterly-report.docx"),  # cross-drive duplicate
    ("household-budget", 1, "invoices/budget.xlsx"),
    ("household-budget", 2, "invoices/budget.xlsx"),           # cross-drive duplicate
    ("old-backup-zip", 2, "archives/old-backup.zip"),
    ("scanned-passport", 1, "invoices/passport-scan.jpg"),     # repeated parent invoices/
    ("birthday-clip", 1, "videos/birthday.mov"),
    ("first-dance-song", 1, "music/first-dance.mp3"),
    ("appliance-manual", 1, "finance/appliance-manual.pdf"),   # repeated parent finance/
    ("project-readme", 1, "code/project/README.md"),
    ("tm-member-doc", 1, "Backups.backupdb/Latest/doc.pdf"),   # Time Machine member sighting
    ("finder-dsstore", 1, "photos/.DS_Store"),
)

#: The Time Machine tree_instance seeded on drive 1; its single member is the
#: ``tm-member-doc`` sighting above (FR-C10 / D3-04 force-keep population).
_TM_ROOT_PATH = "Backups.backupdb"
_TM_MEMBER_PATH = "Backups.backupdb/Latest/doc.pdf"

# ── M1 disposition classifications ─────────────────────────────────────────────
# A representative handful of stage='disposition', tier='rule' rows so the
# placement remainder is well-defined: approved keeps flow on to placement, the
# approved skip:junk is accounted-for and out of the remainder. Force-kept
# populations (sensitive, TM member) carry their keep verdict here too.
# (object_label, source, category, status)
_DISPOSITIONS: tuple[tuple[str, str, str, str], ...] = (
    ("finder-dsstore", "rule:junk", "skip:junk", "approved"),
    ("photo-canon-raw", "rule:default-keep", "keep", "approved"),
    ("quarterly-report", "rule:default-keep", "keep", "approved"),
    ("scanned-passport", "rule:sensitive", "keep", "approved"),
    ("tm-member-doc", "rule:default-keep", "keep", "approved"),
)


def _digest(label: str) -> bytes:
    """Real BLAKE3-256 digest of ``label`` — a 32-byte object hash (DD-4)."""
    return blake3.blake3(label.encode("utf-8")).digest()


def _seed_drive(conn: sqlite3.Connection, drive_no: int) -> tuple[int, int]:
    """Insert one ``devices`` + ``drives`` + ``scans`` row for ``drive_no``.

    Uses a ``complete`` scan so ``v_unaccounted`` (which reads the latest COMPLETE
    scan per drive) sees these files. Returns ``(drive_id, scan_id)``.
    """
    slug = f"m1-drive-{drive_no:02d}"
    device_id = conn.execute(
        "INSERT INTO devices (slug, physical_desc, created_at, updated_at) VALUES (?,?,?,?)",
        (f"{slug}-dev", f"synthetic M1 device {drive_no}", _TS, _TS),
    ).lastrowid
    drive_id = conn.execute(
        "INSERT INTO drives (device_id, slug, media_kind, created_at, updated_at) "
        "VALUES (?,?,?,?,?)",
        (device_id, slug, "flash", _TS, _TS),
    ).lastrowid
    scan_id = conn.execute(
        "INSERT INTO scans (drive_id, started_at, finished_at, status, tool_version) "
        "VALUES (?,?,?,?,?)",
        (drive_id, _TS, _TS, "complete", "fixture"),
    ).lastrowid
    return int(drive_id), int(scan_id)


def build_m1_catalog(path: str | os.PathLike[str]) -> sqlite3.Connection:
    """Build a deterministic synthetic M1 catalog at ``path`` and return its conn.

    Opens (creating) a WAL catalog via :func:`catalog.db.connect`, applies every
    migration (so ``PRAGMA user_version == migrations.SCHEMA_VERSION``), then
    populates a small fixed corpus: two drives, ≥12 objects spanning Tier-1 and
    Tier-2 kinds, cross-drive duplicate sightings, a sensitive object, a
    ``backup:time-machine`` tree with a member file, and a handful of M1
    disposition rule classifications.

    The returned read/write connection is left open (caller closes it — the
    ``m1_catalog`` conftest fixture does so on teardown).
    """
    conn = db.connect(os.fspath(path))
    migrations.apply(conn)

    # (1) drives / scans.
    drive_ids: dict[int, tuple[int, int]] = {
        no: _seed_drive(conn, no) for no in (1, 2)
    }

    # (2) objects — hash, size, sensitive from the corpus spec.
    conn.executemany(
        "INSERT INTO objects (hash, size, sensitive) VALUES (?,?,?) "
        "ON CONFLICT(hash) DO NOTHING",
        [(_digest(label), size, sensitive) for label, size, _kind, sensitive in _OBJECTS],
    )

    _by_label = {label: (_digest(label), size, kind, sensitive)
                 for label, size, kind, sensitive in _OBJECTS}

    # (3) files — one row per sighting via the canonical FILE_UPSERT_SQL column
    #     order (drive_id, first_scan_id, scan_id, path, path_raw, size, mtime,
    #     birthtime, hash, mime, kind, exif, flags, error, excluded_reason).
    file_rows: list[tuple] = []
    for label, drive_no, relpath in _SIGHTINGS:
        digest, size, kind, _sensitive = _by_label[label]
        drive_id, scan_id = drive_ids[drive_no]
        file_rows.append(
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
                kind,
                None,
                0,
                None,
                None,
            )
        )
    conn.executemany(FILE_UPSERT_SQL, file_rows)

    # (4) tree_instances — the Time Machine tree on drive 1, then wire its member
    #     file's advisory tree_instance_id (M1+ populates this column).
    tm_drive_id, _ = drive_ids[1]
    tm_member_digest, tm_member_size, _k, _s = _by_label["tm-member-doc"]
    tm_tree_id = conn.execute(
        "INSERT INTO tree_instances "
        "(drive_id, root_path, kind, tree_hash, member_count, total_bytes, max_mtime, incomplete) "
        "VALUES (?,?,?,?,?,?,?,0)",
        (
            tm_drive_id,
            _TM_ROOT_PATH,
            "backup:time-machine",
            blake3.blake3(b"tm-tree:" + tm_member_digest).digest(),
            1,
            tm_member_size,
            _TS,
        ),
    ).lastrowid
    conn.execute(
        "UPDATE files SET tree_instance_id=? WHERE drive_id=? AND path=?",
        (tm_tree_id, tm_drive_id, _TM_MEMBER_PATH),
    )

    # (5) classifications — the M1 disposition rule rows (stage='disposition',
    #     tier='rule'); objects exist (FR constraint) so the FK resolves.
    conn.executemany(
        "INSERT INTO classifications "
        "(hash, stage, tier, source, category, confidence, input_digest, status, created_at) "
        "VALUES (?, 'disposition', 'rule', ?, ?, NULL, NULL, ?, ?) "
        "ON CONFLICT(hash, stage, tier, source) DO UPDATE SET "
        "category=excluded.category, status=excluded.status, created_at=excluded.created_at",
        [
            (_by_label[label][0], source, category, status, _TS)
            for label, source, category, status in _DISPOSITIONS
        ],
    )

    conn.commit()
    return conn
