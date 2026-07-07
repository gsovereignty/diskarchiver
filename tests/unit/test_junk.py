"""Unit tests for the Tier-1 junk engine + G-11 backup-tree gate (Plan 02-04).

Proves the FR-S6 / D2-05 junk behaviour and — critically — the G-11 tail-risk
guard (T-02-04-01): OS/cache tree patterns fire ONLY inside a directory
confirmed as a full-machine-backup root by **>=2** ``backup_root_markers``, so a
user's ``Documents/`` buried in an ad-hoc backup is never blanket-skipped, and a
single-marker (non-backup) root is left untouched.

All classifiers are pure: they consume the injected rule-pack ``sections`` dict
(the same one ``config.load_rule_pack('junk')`` returns) and touch no OS/DB.
"""

from __future__ import annotations

import pytest

from diskarchiver import config
from diskarchiver.disposition import junk


@pytest.fixture
def rulepack() -> dict:
    """The shipped FR-S6 junk pack (the real seed, D2-22 TOML)."""
    return config.load_rule_pack("junk").sections


@pytest.fixture
def markers(rulepack: dict) -> dict:
    return rulepack["junk_in_os_backup_tree_only"]["backup_root_markers"]


# ── AppleDouble sibling rule (junk-if-sibling) ─────────────────────────────────
def test_appledouble_sibling_present_is_junk() -> None:
    assert junk.appledouble_verdict("._foo.jpg", {"foo.jpg", "bar.txt"}) == "junk"


def test_appledouble_orphan_is_not_junk() -> None:
    # No 'orphan.dat' sibling → may hold resource-fork-only data → never auto-skip.
    assert junk.appledouble_verdict("._orphan.dat", {"something.txt"}) is None


def test_non_appledouble_name_is_none() -> None:
    assert junk.appledouble_verdict("foo.jpg", {"foo.jpg"}) is None


# ── junk_always: matches anywhere, no tree context required ────────────────────
def test_junk_always_matches_anywhere(rulepack: dict) -> None:
    assert junk.match_junk_always(".DS_Store", "a/b/.DS_Store", rulepack) == "junk"
    assert junk.match_junk_always("Thumbs.db", "photos/Thumbs.db", rulepack) == "junk"
    assert junk.match_junk_always("desktop.ini", "x/y/z/desktop.ini", rulepack) == "junk"


def test_junk_always_developer_cache_dir_marker(rulepack: dict) -> None:
    # node_modules/ is a directory marker: any path segment matches.
    assert junk.match_junk_always("foo.js", "proj/node_modules/pkg/foo.js", rulepack) == "junk"
    # *.pyc glob on the basename.
    assert junk.match_junk_always("m.pyc", "pkg/m.pyc", rulepack) == "junk"


def test_junk_always_multi_segment_marker(rulepack: dict) -> None:
    # .m2/repository/ is a TWO-segment directory marker — must match the run.
    assert junk.match_junk_always("x.jar", "home/.m2/repository/g/x.jar", rulepack) == "junk"


def test_ordinary_file_is_not_junk_always(rulepack: dict) -> None:
    assert junk.match_junk_always("resume.pdf", "Documents/resume.pdf", rulepack) is None
    # A bare 'Windows' dir is NOT junk_always — only skippable inside a backup tree.
    assert junk.match_junk_always("Windows", "Windows", rulepack) is None


# ── G-11 backup-tree gate + scoped patterns ────────────────────────────────────
def test_backup_tree_scope(rulepack: dict, markers: dict) -> None:
    # (1) A single marker among the root's children is NOT a backup tree.
    assert junk.is_backup_tree_root({"Program Files"}, markers) is False
    # (2) >=2 windows markers IS a backup tree.
    assert junk.is_backup_tree_root(
        {"Windows/System32", "Program Files", "ProgramData"}, markers
    ) is True
    # (2b) >=2 macos markers IS a backup tree (both OS lists exercised).
    assert junk.is_backup_tree_root(
        {"System/Library/CoreServices", "Library/Preferences"}, markers
    ) is True

    # (3) G1-CRITICAL: a Documents/ subtree inside a confirmed backup tree matches
    #     NO skip pattern → retained (never blanket-skipped).
    assert junk.match_backup_tree_pattern("Users/alice/Documents", rulepack) is None
    assert (
        junk.match_backup_tree_pattern("Users/alice/Documents/tax2019.pdf", rulepack)
        is None
    )

    # (4) Under a single-marker (non-backup) root, the caller never invokes the
    #     backup-tree matcher; and a bare Windows/ is not junk_always → not skipped.
    assert junk.match_junk_always("Windows", "Windows", rulepack) is None


def test_backup_tree_os_and_cache_reasons(rulepack: dict) -> None:
    # windows_tree system entry → 'os'.
    assert junk.match_backup_tree_pattern("Windows/System32", rulepack) == "os"
    assert junk.match_backup_tree_pattern("Windows/System32/kernel32.dll", rulepack) == "os"
    assert junk.match_backup_tree_pattern("Program Files/App/x.exe", rulepack) == "os"
    # macos_tree cache lineage → 'cache'.
    assert junk.match_backup_tree_pattern("Library/Caches/foo", rulepack) == "cache"
    assert junk.match_backup_tree_pattern("Users/bob/Library/Caches/x", rulepack) == "cache"
    assert junk.match_backup_tree_pattern("Library/Logs/system.log", rulepack) == "cache"
    # macos_tree system entry → 'os'.
    assert junk.match_backup_tree_pattern("System/Library/x", rulepack) == "os"
    # app_caches glob → 'cache'.
    assert (
        junk.match_backup_tree_pattern(
            "Users/bob/Google/Chrome/Default/Cache/data", rulepack
        )
        == "cache"
    )


def test_backup_pattern_never_maps_application_or_installer(rulepack: dict) -> None:
    # M1 defers application/installer to Tier-2: no pattern returns them.
    for rel in ("Windows/System32", "Library/Caches/x", "System/Library/y"):
        assert junk.match_backup_tree_pattern(rel, rulepack) in ("os", "cache")


def test_unknown_config_shape_degrades_to_none() -> None:
    # Defensive: an empty/unknown rulepack never yields a false-positive skip.
    assert junk.match_junk_always("x", "a/x", {}) is None
    assert junk.match_backup_tree_pattern("Windows/System32", {}) is None
    assert junk.is_backup_tree_root({"Windows/System32", "Program Files"}, {}) is False
