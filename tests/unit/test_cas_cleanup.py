"""Unit tests for CAS cleanup (D2-13/FR-I2/FR-I3).

Proves: teed-then-skipped objects are unlinked and reset to ``pending`` so they
are excluded from the committed staged-keep tally; keep objects are untouched;
rejected-plan cleanup unlinks only when archived-or-approved and otherwise refuses;
and every mutating path emits an audit event.
"""

from __future__ import annotations

import os
from pathlib import Path

import blake3
import pytest

from diskarchiver.cas import cleanup, store


def _digest(content: bytes) -> bytes:
    return blake3.blake3(content).digest()


def _staging(cas_dest: Path) -> str:
    return os.fspath(cas_dest / "staging")


def _seed_object(conn, digest: bytes, size: int, *, state: str = "staged", sensitive: int = 0):
    conn.execute(
        "INSERT INTO objects(hash, size, state, sensitive) VALUES (?,?,?,?)",
        (digest, size, state, sensitive),
    )
    conn.commit()


def _classify(conn, digest: bytes, category: str, *, status: str = "proposed"):
    conn.execute(
        "INSERT INTO classifications(hash, stage, tier, source, category, status, created_at) "
        "VALUES (?, 'disposition', 'rule', ?, ?, ?, ?)",
        (digest, f"rule:{category}", category, status, "2026-07-07T00:00:00Z"),
    )
    conn.commit()


def _tee_bytes(staging_root: str, digest: bytes, content: bytes) -> str:
    """Materialize a published CAS object on disk (as a broad tee would)."""
    final = store.cas_object_path(staging_root, digest)
    os.makedirs(os.path.dirname(final), exist_ok=True)
    Path(final).write_bytes(content)
    return final


def _events_for(conn, subject: str) -> list[tuple]:
    return conn.execute(
        "SELECT kind, subject FROM events WHERE subject=? ORDER BY id", (subject,)
    ).fetchall()


def test_auto_clean_reclaims_teed_then_skipped(cas_dest, tmp_catalog):
    staging_root = _staging(cas_dest)
    content = b"skipped junk tree file\n" * 20
    digest = _digest(content)
    final = _tee_bytes(staging_root, digest, content)
    _seed_object(tmp_catalog, digest, len(content), state="staged")
    _classify(tmp_catalog, digest, "skip:junk")

    assert cleanup.staged_keep_tally(tmp_catalog) == 0  # skip-disposed, not counted

    cleaned = cleanup.auto_clean_teed_then_skipped(tmp_catalog, staging_root)

    assert cleaned == 1
    assert not os.path.exists(final)  # CAS bytes reclaimed
    state = tmp_catalog.execute(
        "SELECT state FROM objects WHERE hash=?", (digest,)
    ).fetchone()[0]
    assert state == "pending"  # never counted staged-keep (FR-I2)
    assert cleanup.staged_keep_tally(tmp_catalog) == 0
    # mutation emitted an audit event (FR-R4)
    assert ("cas-autoclean", digest.hex()) in _events_for(tmp_catalog, digest.hex())


def test_auto_clean_leaves_keep_object_untouched(cas_dest, tmp_catalog):
    staging_root = _staging(cas_dest)
    content = b"a kept family photo\n" * 20
    digest = _digest(content)
    final = _tee_bytes(staging_root, digest, content)
    _seed_object(tmp_catalog, digest, len(content), state="staged")
    _classify(tmp_catalog, digest, "keep")

    assert cleanup.staged_keep_tally(tmp_catalog) == 1

    cleaned = cleanup.auto_clean_teed_then_skipped(tmp_catalog, staging_root)

    assert cleaned == 0
    assert os.path.exists(final)  # keep object untouched
    state = tmp_catalog.execute(
        "SELECT state FROM objects WHERE hash=?", (digest,)
    ).fetchone()[0]
    assert state == "staged"
    assert cleanup.staged_keep_tally(tmp_catalog) == 1
    assert _events_for(tmp_catalog, digest.hex()) == []  # no mutation, no event


def test_auto_clean_keeps_sensitive_even_inside_skipped_tree(cas_dest, tmp_catalog):
    # D2-04 rescue: a sensitive object is force-kept even with a skip classification.
    staging_root = _staging(cas_dest)
    content = b"wallet.dat secret bytes\n" * 20
    digest = _digest(content)
    final = _tee_bytes(staging_root, digest, content)
    _seed_object(tmp_catalog, digest, len(content), state="staged", sensitive=1)
    _classify(tmp_catalog, digest, "skip:os")

    cleaned = cleanup.auto_clean_teed_then_skipped(tmp_catalog, staging_root)

    assert cleaned == 0
    assert os.path.exists(final)
    assert cleanup.staged_keep_tally(tmp_catalog) == 1


def test_cleanup_rejected_residue_refuses_when_not_archived_or_approved(cas_dest, tmp_catalog):
    staging_root = _staging(cas_dest)
    content = b"rejected residue\n" * 20
    digest = _digest(content)
    final = _tee_bytes(staging_root, digest, content)
    _seed_object(tmp_catalog, digest, len(content), state="staged")

    with pytest.raises(cleanup.CleanupRefused):
        cleanup.cleanup_rejected_residue(tmp_catalog, staging_root, digest)

    assert os.path.exists(final)  # FR-I3: refused, no unlink
    assert _events_for(tmp_catalog, digest.hex()) == []  # refuse path does not mutate


def test_cleanup_rejected_residue_unlinks_when_archived(cas_dest, tmp_catalog):
    staging_root = _staging(cas_dest)
    content = b"verified-in-archive object\n" * 20
    digest = _digest(content)
    final = _tee_bytes(staging_root, digest, content)
    _seed_object(tmp_catalog, digest, len(content), state="archived")

    cleanup.cleanup_rejected_residue(tmp_catalog, staging_root, digest)

    assert not os.path.exists(final)  # gated deletion allowed
    assert ("cas-cleanup", digest.hex()) in _events_for(tmp_catalog, digest.hex())


def test_cleanup_rejected_residue_unlinks_when_approved_decision(cas_dest, tmp_catalog):
    staging_root = _staging(cas_dest)
    content = b"approved skip decision\n" * 20
    digest = _digest(content)
    final = _tee_bytes(staging_root, digest, content)
    _seed_object(tmp_catalog, digest, len(content), state="staged")
    _classify(tmp_catalog, digest, "skip:manual", status="approved")

    cleanup.cleanup_rejected_residue(tmp_catalog, staging_root, digest)

    assert not os.path.exists(final)
    assert ("cas-cleanup", digest.hex()) in _events_for(tmp_catalog, digest.hex())
