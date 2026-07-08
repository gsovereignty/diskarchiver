"""NFR-1 PRIMARY control: no code path ever writes to a source (T-06-01).

Two independent proofs that a scan can never mutate a source drive:

1. **Static source audit** — every ``.py`` under ``src/diskarchiver/`` is scanned
   for a builtin ``open(...)`` (or ``Path.open(...)`` / ``.write_text`` /
   ``.write_bytes``) in write/append/exclusive mode. The tool persists ONLY to the
   catalog via ``sqlite3`` and reads sources memory-mapped / read-only, so there
   must be ZERO write-mode file opens anywhere in the package. Any future write
   path (an "apply"/materialize step) would trip this and demand explicit review.
   The sole sanctioned exception is a write to a user-designated OUTPUT path that
   is provably never a source (e.g. ``export --out report.csv``, FR-Q5); such a
   line must carry the reviewed ``# nfr1-dest-write:`` marker, which is granted
   here line-by-line so an unreviewed write still trips the audit.

2. **Runtime probe** — a full scan is run over a fixture source tree and the tree
   is asserted byte-for-byte unchanged afterwards (same file set, sizes, mtimes,
   and content digests). This catches any write that a static audit could miss.
"""

from __future__ import annotations

import hashlib
import os
import re
from pathlib import Path

from diskarchiver.catalog.writer import CatalogWriter
from diskarchiver.scan import pipeline

_SRC = Path(__file__).resolve().parents[2] / "src" / "diskarchiver"

# Sanctioned DESTINATION-write packages. NFR-1 forbids writing to a *source* drive,
# not to the destination. The content-addressed staging (``cas``) package is the
# tool's only file-write path and writes EXCLUSIVELY under the destination
# ``staging_root`` (temp-in-shard + fsync + os.replace, FR-I1/I4): it opens every
# source read-only and never derives a write path from a source. That destination-
# only invariant is proven at runtime instead — see the CAS "source unchanged"
# tests (``test_cas_store.py`` / ``test_cas_tee.py``) — so the static audit exempts
# this package to avoid a false positive on its legitimate destination writes.
_DEST_WRITE_PKGS = ("cas",)

# A builtin/pathlib open whose mode literal requests write/append/exclusive/update.
# The negative look-behind excludes ``subprocess.Popen(`` and method-style
# ``ExifBatch.open()`` (no mode arg); ``rb``/``r`` read modes never match because
# the class requires a w/a/x/+ character.
_WRITE_OPEN = re.compile(
    r"(?<![\w.])open\s*\(\s*[^,()]+,\s*['\"][^'\"]*[wax+][^'\"]*['\"]"
)
_WRITE_HELPERS = re.compile(r"\.(write_text|write_bytes)\s*\(")

# Line-level opt-out for a SANCTIONED destination write to a user-designated OUTPUT
# path that is provably never a source (e.g. ``export --out report.csv`` — FR-Q5).
# NFR-1 forbids writing to a *source* drive, not to an output file the user names on
# the command line; such a write is the "future write path demanding explicit review"
# this audit's docstring anticipates. Every marked line is reviewed here on purpose:
# the marker must sit on the same line as the write, so a stray/unreviewed write path
# still trips the audit.
_SANCTIONED = re.compile(r"#\s*nfr1-dest-write:")


def _py_sources() -> list[Path]:
    exempt = {_SRC / pkg for pkg in _DEST_WRITE_PKGS}
    return sorted(
        p for p in _SRC.rglob("*.py") if not any(ex in p.parents for ex in exempt)
    )


def test_no_write_mode_open_in_src():
    assert _SRC.is_dir(), f"source package not found at {_SRC}"
    lines_by_file: dict[Path, list[str]] = {}
    offenders: list[str] = []
    for path in _py_sources():
        text = path.read_text(encoding="utf-8")
        lines_by_file[path] = text.splitlines()
        for pat in (_WRITE_OPEN, _WRITE_HELPERS):
            for m in pat.finditer(text):
                line = text.count("\n", 0, m.start()) + 1
                # Skip a line carrying the reviewed destination-write marker.
                if _SANCTIONED.search(lines_by_file[path][line - 1]):
                    continue
                offenders.append(f"{path.relative_to(_SRC.parent.parent)}:{line}: {m.group(0)!r}")
    assert not offenders, (
        "write/append file operations found in src/diskarchiver (NFR-1 forbids "
        "writing to sources; the tool writes only the catalog via sqlite3):\n"
        + "\n".join(offenders)
    )


def _snapshot(root: Path) -> dict[str, tuple[int, int, str]]:
    """Map relpath -> (size, mtime_ns, sha256) for every file under ``root``."""
    snap: dict[str, tuple[int, int, str]] = {}
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            fp = Path(dirpath) / name
            st = fp.stat()
            digest = hashlib.sha256(fp.read_bytes()).hexdigest()
            snap[os.path.relpath(fp, root)] = (st.st_size, st.st_mtime_ns, digest)
    return snap


def test_full_scan_leaves_source_tree_byte_for_byte_unchanged(
    tmp_path, tmp_catalog, fake_platform
):
    # A source fixture with a subdirectory and mixed content.
    src = tmp_path / "src"
    (src / "docs").mkdir(parents=True)
    (src / "a.txt").write_bytes(b"alpha content\n")
    (src / "b.bin").write_bytes(b"\x00\x01\x02\x03binary\n")
    (src / "docs" / "note.md").write_bytes(b"# note\nbody\n")

    before = _snapshot(src)

    now = "2026-07-06T00:00:00Z"
    device_id = tmp_catalog.execute(
        "INSERT INTO devices (slug, physical_desc, created_at, updated_at) VALUES (?,?,?,?)",
        ("d01", "probe usb", now, now),
    ).lastrowid
    drive_id = tmp_catalog.execute(
        "INSERT INTO drives (device_id, slug, media_kind, created_at, updated_at) "
        "VALUES (?,?,?,?,?)",
        (device_id, "d01a", "flash", now, now),
    ).lastrowid
    scan_id = tmp_catalog.execute(
        "INSERT INTO scans (drive_id, started_at, status, tool_version) VALUES (?,?,?,?)",
        (drive_id, now, "running", "0.1.0"),
    ).lastrowid
    tmp_catalog.commit()

    writer = CatalogWriter(tmp_catalog, batch_rows=5, batch_seconds=0.05)
    writer.start()
    try:
        stats = pipeline.scan_drive(
            writer,
            drive_id=drive_id,
            scan_id=scan_id,
            root=os.fspath(src),
            platform=fake_platform,
        )
    finally:
        writer.close()

    assert stats.files_seen >= 3

    after = _snapshot(src)
    # Same file set, sizes, mtimes, and content — the scan touched nothing (NFR-1).
    assert set(after) == set(before)
    assert after == before
