"""Rule-pack loader tests (Plan 02-02, D2-22, FR-S6/FR-S7).

The loader mirrors the existing ``config.load``/``config._overlay`` pattern: it
parses a TOML rule pack via stdlib ``tomllib`` (zero new deps), surfaces a
``version`` + a stable BLAKE3 ``content_hash`` for catalog versioning, and
deep-merges an optional user overlay onto the shipped pack.

Critically it is **fail-closed** (T-02-01): a malformed or missing pack raises
``RulePackError`` — it NEVER returns a silent empty rule set, because an empty
junk pack would stage garbage and an empty bundle pack would defeat FR-S7. This
is the deliberate inverse of the graceful-degrade posture used for optional
platform probes.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from diskarchiver import config

_VALID_PACK = b"""\
version = 3

[junk_always]
macos = [".DS_Store"]

[junk_always.appledouble]
pattern = "._*"
rule = "junk-if-sibling"
"""


def test_load_shipped_junk_pack_preserves_entries() -> None:
    pack = config.load_rule_pack("junk")
    assert pack.name == "junk"
    assert pack.version == 0
    assert pack.sections["junk_always"]["appledouble"]["rule"] == "junk-if-sibling"
    assert ".DS_Store" in pack.sections["junk_always"]["macos"]


def test_load_shipped_bundles_pack_preserves_entries() -> None:
    pack = config.load_rule_pack("bundles")
    assert "media_libraries" in pack.sections
    assert len(pack.sections["name_marker_bundles"]) == 2
    assert ".dmg" in pack.sections["flat_never_bundles"]


def test_version_and_content_hash_surfaced(tmp_path: Path) -> None:
    (tmp_path / "junk.toml").write_bytes(_VALID_PACK)
    pack = config.load_rule_pack("junk", config_dir=tmp_path)
    assert pack.version == 3
    assert isinstance(pack.content_hash, str) and len(pack.content_hash) == 64
    # ``version`` is not carried into sections — only rule families are.
    assert "version" not in pack.sections
    assert pack.sections["junk_always"]["macos"] == [".DS_Store"]


def test_content_hash_is_deterministic(tmp_path: Path) -> None:
    (tmp_path / "junk.toml").write_bytes(_VALID_PACK)
    first = config.load_rule_pack("junk", config_dir=tmp_path)
    second = config.load_rule_pack("junk", config_dir=tmp_path)
    assert first.content_hash == second.content_hash


def test_malformed_pack_raises_rule_pack_error_not_empty(tmp_path: Path) -> None:
    (tmp_path / "junk.toml").write_bytes(b"this is = = not valid toml [[[")
    with pytest.raises(config.RulePackError):
        config.load_rule_pack("junk", config_dir=tmp_path)


def test_missing_pack_raises_rule_pack_error_not_empty(tmp_path: Path) -> None:
    with pytest.raises(config.RulePackError):
        config.load_rule_pack("does-not-exist", config_dir=tmp_path)


def test_overlay_deep_merges_over_shipped_pack(tmp_path: Path) -> None:
    base = tmp_path / "config"
    base.mkdir()
    (base / "junk.toml").write_bytes(_VALID_PACK)
    overlay = tmp_path / "overlay.toml"
    overlay.write_bytes(
        b"[junk_always]\nwindows = [\"Thumbs.db\"]\n"
        b"[junk_always.appledouble]\nrule = \"keep\"\n"
    )
    pack = config.load_rule_pack("junk", config_dir=base, overlay_path=overlay)
    # New section key from the overlay is present ...
    assert pack.sections["junk_always"]["windows"] == ["Thumbs.db"]
    # ... the untouched base key survives ...
    assert pack.sections["junk_always"]["macos"] == [".DS_Store"]
    # ... and the overlapping leaf is overridden by the overlay.
    assert pack.sections["junk_always"]["appledouble"]["rule"] == "keep"


def test_missing_overlay_path_is_ignored(tmp_path: Path) -> None:
    (tmp_path / "junk.toml").write_bytes(_VALID_PACK)
    pack = config.load_rule_pack(
        "junk", config_dir=tmp_path, overlay_path=tmp_path / "absent.toml"
    )
    assert pack.sections["junk_always"]["appledouble"]["rule"] == "junk-if-sibling"
