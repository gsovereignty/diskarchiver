"""Embedded mnemonic wordlists + BIP-0039 checksum validation (FR-S11, D2-09).

The BIP-0039 (2048-word) and Monero (1626-word) English wordlists ship as vendored
public-domain data modules (:mod:`.bip39_english`, :mod:`.monero_english`) — no pip
dependency, honoring the locked stack (A4). Provenance is guarded loudly: the loaders
assert the exact word counts so a corrupted / truncated list fails fast rather than
silently reducing sensitive-detection recall (recall-first, D2-06).

:func:`bip39_checksum_valid` re-implements the BIP-0039 checksum with stdlib
``hashlib`` only: it maps each word to its 11-bit index, concatenates the index bits,
splits them into entropy + checksum bits, and returns True iff the trailing checksum
bits equal the leading bits of ``SHA-256(entropy)``. A valid checksum lets the sensitive
detector raise confidence on a plaintext-seed hit; an invalid one still over-flags the
run (D2-06), it just does not gain the confidence boost.
"""

from __future__ import annotations

import hashlib

from .bip39_english import WORDS as _BIP39_WORDS
from .monero_english import WORDS as _MONERO_WORDS

#: Canonical exact lengths. A mismatch is a corrupted vendored list — fail loud.
BIP39_WORD_COUNT = 2048
MONERO_WORD_COUNT = 1626

#: Valid BIP-0039 mnemonic lengths (12/15/18/21/24 words) and their entropy/checksum
#: split in bits. total_bits = ENT + CS where CS = ENT / 32 and ENT = words * 11 - CS.
_BIP39_VALID_LENGTHS = (12, 15, 18, 21, 24)

#: Monero mnemonics are a fixed 25 words (24 seed words + 1 checksum word).
MONERO_MNEMONIC_LENGTH = 25


def load_bip39() -> tuple[str, ...]:
    """Return the canonical BIP-0039 English wordlist (exactly 2048 words)."""
    if len(_BIP39_WORDS) != BIP39_WORD_COUNT:
        raise ValueError(
            f"BIP39 wordlist corrupted: expected {BIP39_WORD_COUNT} words, "
            f"got {len(_BIP39_WORDS)}"
        )
    return _BIP39_WORDS


def load_monero() -> tuple[str, ...]:
    """Return the canonical Monero English wordlist (exactly 1626 words)."""
    if len(_MONERO_WORDS) != MONERO_WORD_COUNT:
        raise ValueError(
            f"Monero wordlist corrupted: expected {MONERO_WORD_COUNT} words, "
            f"got {len(_MONERO_WORDS)}"
        )
    return _MONERO_WORDS


#: Precomputed word -> 11-bit index map for BIP-0039 (built once at import).
BIP39_INDEX: dict[str, int] = {w: i for i, w in enumerate(load_bip39())}

#: Precomputed Monero word set for O(1) membership tests (built once at import).
MONERO_WORDS: frozenset[str] = frozenset(load_monero())


def bip39_checksum_valid(words: list[str] | tuple[str, ...]) -> bool:
    """Return True iff ``words`` is a valid checksummed BIP-0039 mnemonic run.

    Accepts the valid lengths 12/15/18/21/24. Returns False for any invalid length
    or any word not present in the 2048-word list — never raises (the caller
    over-flags regardless of the checksum verdict, D2-06).
    """
    n = len(words)
    if n not in _BIP39_VALID_LENGTHS:
        return False
    try:
        bit_str = "".join(f"{BIP39_INDEX[w]:011b}" for w in words)
    except KeyError:
        return False  # a word outside the canonical list

    total_bits = n * 11
    checksum_bits = total_bits // 33  # CS = ENT / 32, and total = ENT + CS
    entropy_bits = total_bits - checksum_bits

    entropy_int = int(bit_str[:entropy_bits], 2)
    entropy_bytes = entropy_int.to_bytes(entropy_bits // 8, "big")
    digest = hashlib.sha256(entropy_bytes).digest()

    expected = "".join(f"{b:08b}" for b in digest)[:checksum_bits]
    actual = bit_str[entropy_bits:]
    return expected == actual
