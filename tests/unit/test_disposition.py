"""Unit tests for the Tier-1 disposition rules (Plan 02-04, FR-C9).

Task 2 covers the pure surface: the exact v1 reason vocabulary, the ``skip()``
guard (no un-vocabularied category can reach the catalog, T-02-04-05), the
deterministic ``reason_precedence``, and the directory-granularity classifier
(``classify_directory``) — default-keep on ambiguity (D2-03), skip:empty for
empty dirs, and never skip:junk at directory level (junk is file-level, D2-05).

Task 3 covers keep-dominance object-verdict composition through the single
writer, with the sensitive (D2-04) and Time Machine (D2-04) force-keep overrides.
"""

from __future__ import annotations

import sqlite3

import pytest

from diskarchiver import config
from diskarchiver.catalog.writer import CatalogWriter
from diskarchiver.disposition import rules


@pytest.fixture
def rulepack() -> dict:
    return config.load_rule_pack("junk").sections


# ── vocabulary + skip() guard ──────────────────────────────────────────────────
def test_vocab_is_exact_spec_v1_set() -> None:
    assert rules.SKIP_REASONS == frozenset(
        {"os", "application", "cache", "installer", "junk", "empty"}
    )
    assert rules.KEEP == "keep"


def test_skip_builds_prefixed_reason() -> None:
    assert rules.skip("os") == "skip:os"
    assert rules.skip("junk") == "skip:junk"


def test_skip_rejects_unvocabularied_reason() -> None:
    with pytest.raises(ValueError):
        rules.skip("bogus")


def test_reason_precedence_is_deterministic() -> None:
    assert rules.reason_precedence({"junk", "os"}) == "os"
    assert rules.reason_precedence({"empty", "cache"}) == "cache"
    assert rules.reason_precedence({"junk", "empty"}) == "junk"
    assert rules.reason_precedence({"cache"}) == "cache"


# ── classify_directory (directory-granularity, D2-01/03) ───────────────────────
def test_empty_directory_is_skip_empty(rulepack: dict) -> None:
    v = rules.classify_directory("some/dir", [], is_in_backup_tree=False, rulepack=rulepack)
    assert v.verdict == "skip:empty"
    assert v.reason == "empty"


def test_directory_with_only_junk_is_skip_empty(rulepack: dict) -> None:
    v = rules.classify_directory(
        "some/dir", [".DS_Store", "Thumbs.db"], is_in_backup_tree=False, rulepack=rulepack
    )
    assert v.verdict == "skip:empty"


def test_unmatched_directory_defaults_to_keep(rulepack: dict) -> None:
    v = rules.classify_directory(
        "My Documents/2008", ["a.jpg", "b.jpg"], is_in_backup_tree=False, rulepack=rulepack
    )
    assert v.verdict == rules.KEEP
    assert v.reason is None


def test_backup_tree_windows_skip_os_peer_documents_keep(rulepack: dict) -> None:
    win = rules.classify_directory(
        "Windows/System32", ["k.dll"], is_in_backup_tree=True, rulepack=rulepack
    )
    assert win.verdict == "skip:os"
    docs = rules.classify_directory(
        "Users/bob/Documents", ["cv.pdf"], is_in_backup_tree=True, rulepack=rulepack
    )
    assert docs.verdict == rules.KEEP


def test_classify_directory_never_returns_skip_junk(rulepack: dict) -> None:
    # A dir with junk + a real file → keep (junk is file-level, applied in Task 3).
    v = rules.classify_directory(
        "d", [".DS_Store", "real.txt"], is_in_backup_tree=False, rulepack=rulepack
    )
    assert v.verdict == rules.KEEP
    # All-junk dir → skip:empty, NOT skip:junk.
    alljunk = rules.classify_directory(
        "d", [".DS_Store"], is_in_backup_tree=False, rulepack=rulepack
    )
    assert alljunk.verdict != "skip:junk"
