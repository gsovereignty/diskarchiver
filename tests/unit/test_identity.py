"""Identity matching + contradiction detection unit tests (FR-D3/FR-D3a).

Covers the safety-critical ranking and reformat/swap detection:
  * an exact ``volume_uuid`` match ranks above any fs-signature match;
  * no-UUID media (FAT32/optical) is matched purely by fs-signature and never
    auto-creates a record;
  * a reused label carried by a DIFFERENT ``volume_uuid`` does NOT resolve to the
    stored record (G-1 — never trust a reused label / mount path);
  * a stored-vs-observed mismatch on ``volume_uuid`` / ``capacity_bytes`` /
    ``fs_type`` each raises a contradiction (reformatted / swapped drive, FR-D3a).
"""

from __future__ import annotations

import types

from diskarchiver import identity as ident


def _identity(**over):
    base = dict(
        uuid="UUID-A",
        hw_serial="SER-A",
        fs_type="apfs",
        capacity_bytes=64 * 1024**3,
        free_bytes=32 * 1024**3,
        label="BACKUP",
        media_kind="flash",
    )
    base.update(over)
    return types.SimpleNamespace(**base)


def _drive(**over):
    d = dict(
        slug="drive-a",
        volume_uuid="UUID-A",
        fs_signature=None,
        label="BACKUP",
        fs_type="apfs",
        capacity_bytes=64 * 1024**3,
    )
    d.update(over)
    # Compose the stored signature from the same rule unless overridden.
    if d["fs_signature"] is None:
        d["fs_signature"] = ident.fs_signature(
            types.SimpleNamespace(
                fs_type=d["fs_type"],
                label=d["label"],
                hw_serial=over.get("hw_serial", "SER-A"),
                capacity_bytes=d["capacity_bytes"],
            )
        )
    return d


def test_fs_signature_composition_order():
    sig = ident.fs_signature(_identity())
    # fstype|label|hw_serial|capacity_bytes
    assert sig == f"apfs|BACKUP|SER-A|{64 * 1024**3}"


def test_exact_uuid_match_ranks_above_fs_signature():
    identity = _identity(uuid="UUID-A")
    # by_uuid matches on UUID but has a deliberately different signature;
    # by_sig matches the signature but carries a different UUID.
    by_uuid = _drive(slug="by-uuid", volume_uuid="UUID-A", label="OTHER")
    by_sig = _drive(
        slug="by-sig",
        volume_uuid="UUID-Z",
        fs_signature=ident.fs_signature(identity),
    )
    match = ident.propose_match(identity, [by_sig, by_uuid])
    assert match is not None
    assert match.slug == "by-uuid"
    assert match.matched_by == "volume_uuid"


def test_no_uuid_media_matches_by_fs_signature_and_never_autocreates():
    identity = _identity(uuid=None)
    stored = _drive(
        slug="fat-stick",
        volume_uuid=None,
        fs_signature=ident.fs_signature(identity),
    )
    match = ident.propose_match(identity, [stored])
    assert match is not None
    assert match.slug == "fat-stick"
    assert match.matched_by == "fs_signature"
    # Nothing plausible → None (caller offers create-new; propose_match never creates).
    assert ident.propose_match(_identity(uuid=None, label="NOPE", hw_serial="X"), [stored]) is None


def test_reused_label_different_uuid_does_not_match():
    # Same label / capacity / fs, but a DIFFERENT observed UUID → must NOT resolve.
    stored = _drive(slug="original", volume_uuid="UUID-A")
    observed = _identity(uuid="UUID-B")
    assert ident.propose_match(observed, [stored]) is None


def test_uuid_mismatch_is_contradiction_not_match():
    stored = _drive(volume_uuid="UUID-A")
    observed = _identity(uuid="UUID-B")
    c = ident.detect_contradiction(observed, stored)
    assert c is not None
    assert "volume_uuid" in c.fields


def test_capacity_mismatch_is_contradiction():
    stored = _drive(capacity_bytes=64 * 1024**3)
    observed = _identity(capacity_bytes=16 * 1024**3)
    c = ident.detect_contradiction(observed, stored)
    assert c is not None
    assert "capacity_bytes" in c.fields


def test_fs_type_mismatch_is_contradiction():
    stored = _drive(fs_type="apfs")
    observed = _identity(fs_type="exfat")
    c = ident.detect_contradiction(observed, stored)
    assert c is not None
    assert "fs_type" in c.fields


def test_matching_signals_have_no_contradiction():
    stored = _drive()
    assert ident.detect_contradiction(_identity(), stored) is None


def test_capacity_within_tolerance_is_not_contradiction():
    # Vendor GB vs GiB / slack rounding must not trip the reformat detector.
    stored = _drive(capacity_bytes=64_000_000_000)
    observed = _identity(capacity_bytes=64 * 1024**3)  # ~64 GiB vs 64 GB
    assert ident.detect_contradiction(observed, stored) is None


def test_null_stored_uuid_does_not_contradict():
    # No-UUID media: a NULL stored UUID never contradicts an observed one.
    stored = _drive(volume_uuid=None)
    observed = _identity(uuid="UUID-NEW")
    c = ident.detect_contradiction(observed, stored)
    assert c is None or "volume_uuid" not in c.fields
