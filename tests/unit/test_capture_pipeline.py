"""Per-entry proofs for ``scan.capture.capture_drive`` (§11.2.4, D2-10/D2-12/D2-04).

Drives ``capture_drive`` over synthetic trees with a real file-backed catalog + the
real ``cas.store`` publish protocol, proving the single-read fused tee, the
never-stage-skipped file-level skip, the sensitive/TM D2-04 rescue, never-stage-known,
NFR-1 source immutability, and the injectable-hash-seam parity with ``scan_drive``.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

from diskarchiver import config as config_mod
from diskarchiver.cas import store as cas_store
from diskarchiver.catalog.writer import CatalogWriter
from diskarchiver.disposition.bundles import BundleConfig
from diskarchiver.scan import capture, hasher, walk

_NOW = "2026-07-07T00:00:00Z"


def _seed_drive(conn) -> tuple[int, int]:
    device_id = conn.execute(
        "INSERT INTO devices (slug, physical_desc, created_at, updated_at) VALUES (?,?,?,?)",
        ("dcap", "capture usb", _NOW, _NOW),
    ).lastrowid
    drive_id = conn.execute(
        "INSERT INTO drives (device_id, slug, media_kind, created_at, updated_at) "
        "VALUES (?,?,?,?,?)",
        (device_id, "dcap-a", "flash", _NOW, _NOW),
    ).lastrowid
    scan_id = conn.execute(
        "INSERT INTO scans (drive_id, started_at, status, tool_version) VALUES (?,?,?,?)",
        (drive_id, _NOW, "running", "0.2.0"),
    ).lastrowid
    conn.commit()
    return drive_id, scan_id


def _junk_rules():
    return config_mod.load_rule_pack("junk").sections


def _sensitive_cfg():
    return config_mod.load_rule_pack("sensitive").sections["sensitive"]


def _bundle_cfg():
    return BundleConfig.from_sections(config_mod.load_rule_pack("bundles").sections)


def _run(conn, drive_id, scan_id, root, fake_platform, staging_root, **kw):
    writer = CatalogWriter(conn, batch_rows=4, batch_seconds=0.05)
    writer.start()
    try:
        stats = capture.capture_drive(
            writer,
            drive_id=drive_id,
            scan_id=scan_id,
            root=os.fspath(root),
            platform=fake_platform,
            cas_store=cas_store,
            staging_root=os.fspath(staging_root),
            junk_rules=_junk_rules(),
            sensitive_config=_sensitive_cfg(),
            bundle_config=_bundle_cfg(),
            **kw,
        )
    finally:
        writer.close()
    return stats


def _staged_hashes(conn):
    return {row[0] for row in conn.execute("SELECT hash FROM objects WHERE state='staged'")}


def _file_hash(conn, path):
    row = conn.execute("SELECT hash FROM files WHERE path=?", (path,)).fetchone()
    return row[0] if row else None


def test_keep_candidate_teed_in_single_source_read(tmp_path, tmp_catalog, fake_platform):
    src = tmp_path / "src"
    src.mkdir()
    (src / "keep.txt").write_bytes(b"important user document\n" * 100)
    staging = tmp_path / "dest" / "staging"
    staging.mkdir(parents=True)
    drive_id, scan_id = _seed_drive(tmp_catalog)

    # Spy the fused tee read: count one source read-open per teed file.
    tee_calls: dict[str, int] = {}
    plain_calls: dict[str, int] = {}

    def spy_tee(abs_path, size, staging_root, cutoff, header_n):
        tee_calls[abs_path] = tee_calls.get(abs_path, 0) + 1
        return cas_store.hash_and_tee_temp(abs_path, size, staging_root, cutoff, header_n)

    def spy_hash(abs_path, size, cutoff):
        plain_calls[abs_path] = plain_calls.get(abs_path, 0) + 1
        return hasher.hash_file(abs_path, size, cutoff)

    _run(
        tmp_catalog, drive_id, scan_id, src, fake_platform, staging,
        tee_hash_fn=spy_tee, hash_fn=spy_hash,
    )

    keep_abs = os.fspath(src / "keep.txt")
    # Exactly ONE source read for the teed keep file, and NOT via the plain hasher.
    assert tee_calls[keep_abs] == 1
    assert keep_abs not in plain_calls
    # A CAS object exists under staging/objects/<b3:0-2>/<b3>, published via finalize.
    digest = _file_hash(tmp_catalog, "keep.txt")
    assert digest is not None
    obj_path = cas_store.cas_object_path(os.fspath(staging), digest)
    assert os.path.exists(obj_path)
    assert Path(obj_path).read_bytes() == (src / "keep.txt").read_bytes()
    assert digest in _staged_hashes(tmp_catalog)
    # No leftover capture temp (the single read produced the published object).
    residue = list((staging / "objects").glob(".tmp-capture-*"))
    assert residue == []


def test_skip_rule_match_is_catalogued_but_not_teed(tmp_path, tmp_catalog, fake_platform):
    src = tmp_path / "src"
    src.mkdir()
    (src / ".DS_Store").write_bytes(b"\x00\x01 finder junk metadata\n")
    (src / "keep.txt").write_bytes(b"keep me\n")
    staging = tmp_path / "dest" / "staging"
    staging.mkdir(parents=True)
    drive_id, scan_id = _seed_drive(tmp_catalog)

    _run(tmp_catalog, drive_id, scan_id, src, fake_platform, staging)

    # The junk file is catalogued (hash set) ...
    junk_hash = _file_hash(tmp_catalog, ".DS_Store")
    assert junk_hash is not None
    # ... but NO CAS object was created for it (never-stage-skipped, D2-12).
    junk_obj = cas_store.cas_object_path(os.fspath(staging), junk_hash)
    assert not os.path.exists(junk_obj)
    assert junk_hash not in _staged_hashes(tmp_catalog)
    # And no capture temp residue was left behind.
    assert list((staging / "objects").glob(".tmp-capture-*")) == []
    # The ordinary keep file WAS staged.
    keep_hash = _file_hash(tmp_catalog, "keep.txt")
    assert keep_hash in _staged_hashes(tmp_catalog)


def test_sensitive_hit_in_skip_ruled_file_is_rescued(tmp_path, tmp_catalog, fake_platform):
    src = tmp_path / "src"
    src.mkdir()
    # A file whose NAME matches a Tier-1 skip rule AND is sensitive: it MUST be teed.
    (src / "wallet.dat").write_bytes(b"\x00\x61\xff some wallet bytes\n")
    staging = tmp_path / "dest" / "staging"
    staging.mkdir(parents=True)
    drive_id, scan_id = _seed_drive(tmp_catalog)

    # Custom junk rulepack that would skip wallet.dat; the real sensitive pack flags
    # it by the filename layer, forcing the D2-04 rescue tee.
    junk_rules = {"junk_always": {"custom": ["wallet.dat"]}}

    writer = CatalogWriter(tmp_catalog, batch_rows=4, batch_seconds=0.05)
    writer.start()
    try:
        capture.capture_drive(
            writer,
            drive_id=drive_id,
            scan_id=scan_id,
            root=os.fspath(src),
            platform=fake_platform,
            cas_store=cas_store,
            staging_root=os.fspath(staging),
            junk_rules=junk_rules,
            sensitive_config=_sensitive_cfg(),
        )
    finally:
        writer.close()

    digest = _file_hash(tmp_catalog, "wallet.dat")
    assert digest is not None
    # Rescued: staged in the CAS despite the skip-rule match (D2-04).
    assert os.path.exists(cas_store.cas_object_path(os.fspath(staging), digest))
    assert digest in _staged_hashes(tmp_catalog)
    # objects.sensitive=1 and the files.flags sensitive bit is set (FLAG_SENSITIVE).
    (sens,) = tmp_catalog.execute(
        "SELECT sensitive FROM objects WHERE hash=?", (digest,)
    ).fetchone()
    assert sens == 1
    (flags,) = tmp_catalog.execute(
        "SELECT flags FROM files WHERE path='wallet.dat'"
    ).fetchone()
    assert flags & walk.FLAG_SENSITIVE


def test_already_known_object_is_discarded_not_republished(
    tmp_path, tmp_catalog, fake_platform
):
    src = tmp_path / "src"
    src.mkdir()
    content = b"already in the archive\n" * 10
    (src / "dup.bin").write_bytes(content)
    staging = tmp_path / "dest" / "staging"
    staging.mkdir(parents=True)
    drive_id, scan_id = _seed_drive(tmp_catalog)

    # Pre-seed the CAS with the object (never-stage-known short-circuit target).
    digest = hasher.hash_file(os.fspath(src / "dup.bin"), len(content))
    pre = cas_store.cas_object_path(os.fspath(staging), digest)
    os.makedirs(os.path.dirname(pre), exist_ok=True)
    Path(pre).write_bytes(content)
    pre_ino = os.stat(pre).st_ino

    _run(tmp_catalog, drive_id, scan_id, src, fake_platform, staging)

    # The pre-existing object was NOT re-published (same inode; finalize discarded
    # the redundant capture temp — never-stage-known, §11.2.1).
    assert os.stat(pre).st_ino == pre_ino
    assert list((staging / "objects").glob(".tmp-capture-*")) == []
    assert digest in _staged_hashes(tmp_catalog)


def test_no_source_open_in_write_mode_leaves_tree_unchanged(
    tmp_path, tmp_catalog, fake_platform
):
    src = tmp_path / "src"
    (src / "sub").mkdir(parents=True)
    (src / "a.txt").write_bytes(b"alpha\n")
    (src / "sub" / "b.bin").write_bytes(b"\x00\x01\x02beta\n")
    staging = tmp_path / "dest" / "staging"
    staging.mkdir(parents=True)
    drive_id, scan_id = _seed_drive(tmp_catalog)

    def _snap(root):
        out = {}
        for dp, _d, files in os.walk(root):
            for n in files:
                fp = Path(dp) / n
                st = fp.stat()
                out[os.path.relpath(fp, root)] = (
                    st.st_size, st.st_mtime_ns, hashlib.sha256(fp.read_bytes()).hexdigest()
                )
        return out

    before = _snap(src)
    _run(tmp_catalog, drive_id, scan_id, src, fake_platform, staging)
    after = _snap(src)
    assert after == before  # NFR-1: capture never mutates a source.


def test_index_only_mode_hashes_but_never_tees(tmp_path, tmp_catalog, fake_platform):
    """hash_fn injection parity + FR-I5 no-CAS index-only path."""
    src = tmp_path / "src"
    src.mkdir()
    (src / "doc.txt").write_bytes(b"index only, no destination\n")
    drive_id, scan_id = _seed_drive(tmp_catalog)

    injected: dict[str, int] = {}

    def spy_hash(abs_path, size, cutoff):
        injected[abs_path] = injected.get(abs_path, 0) + 1
        return hasher.hash_file(abs_path, size, cutoff)

    writer = CatalogWriter(tmp_catalog, batch_rows=4, batch_seconds=0.05)
    writer.start()
    try:
        stats = capture.capture_drive(
            writer,
            drive_id=drive_id,
            scan_id=scan_id,
            root=os.fspath(src),
            platform=fake_platform,
            cas_store=None,  # index-only: no destination
            junk_rules=_junk_rules(),
            hash_fn=spy_hash,
        )
    finally:
        writer.close()

    # The injected hasher drove the whole pipeline (parity with scan_drive's seam).
    assert injected[os.fspath(src / "doc.txt")] == 1
    # A files row with a hash exists, but zero objects are staged (no CAS writes).
    assert _file_hash(tmp_catalog, "doc.txt") is not None
    assert _staged_hashes(tmp_catalog) == set()
    assert stats.objects_staged == 0
