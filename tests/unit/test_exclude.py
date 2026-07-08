"""Unit tests for the scan path-exclusion matcher (G1, R6).

Covers the LOCKED matching semantics: subtree/prefix form (no partial-name false
match), case-sensitive filename-glob form, nesting, and the CLI-extends-config
reason plumbing (CLI takes precedence). Also asserts the empty matcher is None.
"""

from __future__ import annotations

from diskarchiver.scan.exclude import (
    REASON_CONFIG,
    REASON_USER_REQUESTED,
    compile_excludes,
)


def _matcher(cli=(), config=()):
    return compile_excludes(cli_patterns=list(cli), config_patterns=list(config))


# ── subtree / prefix form (no glob metachar) ──────────────────────────────────
def test_subtree_match_exact_and_child():
    m = _matcher(cli=[".bitcoin"])
    assert m.match(".bitcoin") == REASON_USER_REQUESTED
    assert m.match(".bitcoin/wallet.dat") == REASON_USER_REQUESTED
    assert m.match(".bitcoin/keys/priv.dat") == REASON_USER_REQUESTED


def test_subtree_no_partial_name_false_match():
    # ".bitcoinX" must NOT be caught by the ".bitcoin" subtree rule (R6 guard).
    m = _matcher(cli=[".bitcoin"])
    assert m.match(".bitcoinX") is None
    assert m.match(".bitcoinX/y") is None


def test_nested_subtree_match_and_sibling_guard():
    m = _matcher(cli=["a/b"])
    assert m.match("a/b") == REASON_USER_REQUESTED
    assert m.match("a/b/c/d.txt") == REASON_USER_REQUESTED
    # "a/bc" is a sibling, not a child of "a/b".
    assert m.match("a/bc") is None


# ── filename-glob form (has glob metachar) ────────────────────────────────────
def test_glob_matches_basename_at_any_depth():
    m = _matcher(cli=["*.dmg"])
    assert m.match("x.dmg") == REASON_USER_REQUESTED
    assert m.match("a/b/c.dmg") == REASON_USER_REQUESTED


def test_glob_no_false_match():
    m = _matcher(cli=["*.dmg"])
    assert m.match("x.dmgx") is None
    assert m.match("notes.txt") is None


def test_glob_is_case_sensitive():
    # "*.DMG" must NOT match "x.dmg" — deterministic over recorded paths.
    m = _matcher(cli=["*.DMG"])
    assert m.match("x.dmg") is None
    assert m.match("x.DMG") == REASON_USER_REQUESTED


# ── reason plumbing: CLI extends config and takes precedence ───────────────────
def test_config_reason_and_cli_reason_distinct():
    m = _matcher(cli=["*.dmg"], config=[".bitcoin"])
    assert m.match("installer.dmg") == REASON_USER_REQUESTED
    assert m.match(".bitcoin/wallet.dat") == REASON_CONFIG


def test_cli_wins_when_path_matches_both_sources():
    # Same pattern from both sources → CLI (user-requested) wins (checked first).
    m = _matcher(cli=[".bitcoin"], config=[".bitcoin"])
    assert m.match(".bitcoin/wallet.dat") == REASON_USER_REQUESTED


# ── empty matcher ─────────────────────────────────────────────────────────────
def test_empty_matcher_is_none():
    assert _matcher() is None
    assert compile_excludes() is None


def test_empty_matcher_returns_none_for_every_path_when_no_patterns():
    # Guard the "None when both empty" contract explicitly — the caller passes
    # exclude=None into scan_drive, so there is no matcher object to query.
    assert _matcher(cli=[], config=[]) is None
