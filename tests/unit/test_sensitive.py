"""FR-S11 sensitive-material detector — the G1-critical recall + safety suite.

Three concerns, all synthetic (NEVER a real key/seed/funds — every fixture is built
programmatically from public data):

  * Task 1 — wordlist provenance + BIP-0039 checksum + rule-pack authoring:
    the vendored lists are the exact canonical lengths (2048 / 1626), the checksum
    validator accepts the canonical zero-entropy vector and rejects a tampered one,
    and ``config/sensitive.toml`` exposes every named-tool pattern.
  * Task 2 — each detection layer flags its representative synthetic artifact, the
    force-keep helper sets FLAG_SENSITIVE, and the detector degrades (never raises)
    on an unreadable file / missing wordlist.
  * Task 3 — the labelled-corpus 100% recall gate over every D2-09 named tool, the
    secret-redaction gate (no secret in any log / hit object / exception), and the
    byte-ceiling gate (read <= max_sniff_bytes, source opened once read-only, and
    files over max_sniff_file_size skip the content-sniff).
"""

from __future__ import annotations

from diskarchiver import config
from diskarchiver.disposition import wordlists

# The canonical BIP-0039 zero-entropy reference vector: eleven lowest-index words
# ("abandon", index 0) followed by the checksum word ("about", index 3). This is the
# well-known all-zero-entropy 12-word mnemonic and is public reference data, not a seed.
_ZERO_ENTROPY_VECTOR = ["abandon"] * 11 + ["about"]


def _sensitive_pack() -> dict:
    """Load the shipped sensitive rule pack's ``[sensitive]`` section (02-02 loader)."""
    return config.load_rule_pack("sensitive").sections["sensitive"]


# --------------------------------------------------------------------------- #
# Task 1: wordlist provenance + BIP-0039 checksum + config authoring
# --------------------------------------------------------------------------- #


def test_wordlist_bip39_exact_count():
    assert len(wordlists.load_bip39()) == 2048


def test_wordlist_monero_exact_count():
    assert len(wordlists.load_monero()) == 1626


def test_wordlist_bip39_canonical_boundaries():
    words = wordlists.load_bip39()
    assert words[0] == "abandon"
    assert words[3] == "about"
    assert words[-1] == "zoo"


def test_checksum_accepts_canonical_zero_entropy_vector():
    assert wordlists.bip39_checksum_valid(_ZERO_ENTROPY_VECTOR) is True


def test_checksum_rejects_tampered_final_word():
    tampered = _ZERO_ENTROPY_VECTOR[:-1] + ["zoo"]  # swap checksum word for another list word
    assert wordlists.bip39_checksum_valid(tampered) is False


def test_checksum_rejects_non_list_word():
    bad = _ZERO_ENTROPY_VECTOR[:-1] + ["notabip39word"]
    assert wordlists.bip39_checksum_valid(bad) is False


def test_checksum_rejects_invalid_length():
    assert wordlists.bip39_checksum_valid(["abandon"] * 13) is False


def test_config_sensitive_parses_and_has_extension_ids():
    sections = _sensitive_pack()
    ext = sections["extension_ids"]
    assert ext["metamask"] == "nkbihfbeogaeaoehlefnkodbefgpgknn"
    assert ext["rabby"] == "acmacodkjbdgmoleebolmdjonilkdbch"
    assert ext["trust"] == "egjidjbpglichdcondbcbdnbeeppgdph"


def test_config_sensitive_covers_named_tool_patterns():
    sections = _sensitive_pack()
    filenames = sections["filenames"]
    assert "wallet.dat" in filenames["exact"]
    assert "default_wallet" in filenames["exact"]
    assert "*.keys" in filenames["globs"]
    # bounded-sniff knobs present for the byte-ceiling contract
    assert sections["max_sniff_bytes"] == 65536
    assert sections["max_sniff_file_size"] == 1048576
