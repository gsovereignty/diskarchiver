"""Labelled, secret-free sensitive-material corpus skeleton (Phase 2 / M1).

This is the seed the FR-S11 recall test (02-06) grows into. It writes a small
set of labelled artifacts under a pytest tmp root, each shaped like the crypto /
wallet / key material the D2-09 sensitive rules must catch, but carrying NO real
secret material — only:

* the *published* BIP39 test vector (the canonical all-"abandon…about" phrase),
* magic-byte stubs (Berkeley-DB / KDBX signatures) with no payload,
* dummy-field JSON shaped like an Ethereum keystore / a browser-extension vault,
* freshly-generated *throwaway* PEM/OpenSSH key blocks (random, non-recoverable),
* decoy strings shaped like WIF / EVM-hex keys and a Monero 25-word phrase.

Plain benign decoys (a normal ``.txt`` / ``.json``) are also written as negative
controls (they must NOT flag); their relpaths are exposed via
:data:`DECOY_RELPATHS` and are intentionally NOT returned as
:class:`SensitiveItem`\\ s.

This corpus contains no real key/seed material; recall is validated against a
fuller, real corpus at M2 (A3). Detection code must log only the hit path + rule
id, never the matched bytes (V7).
"""

from __future__ import annotations

import base64
import json
import os
from dataclasses import dataclass

# Every D2-09 tool family, reserved as a stable ``expected_rule_family`` label so
# 02-06 can grow this skeleton without renaming. Families with no artifact yet
# (Electrum / MultiBit) are reserved here and materialized at M2.
RESERVED_RULE_FAMILIES: tuple[str, ...] = (
    "seed:bip39",
    "seed:monero",
    "key:pem-openssh",
    "key:wif",
    "key:evm-hex",
    "wallet:bitcoin-core",
    "wallet:electrum",
    "wallet:multibit",
    "wallet:keepass",
    "wallet:ethereum-keystore",
    "wallet:browser-extension",
)

# Berkeley-DB magic (Bitcoin Core wallet.dat header) and KDBX (KeePass) signature.
_BDB_MAGIC = (0x00053162).to_bytes(4, "big")
_KDBX_MAGIC = (0x9AA2D903).to_bytes(4, "little")

# Published BIP39 12-word test vector (all-zero entropy → "abandon" ×11 + "about").
# This is a WELL-KNOWN public test vector, not a live seed.
_BIP39_TEST_VECTOR = " ".join(["abandon"] * 11 + ["about"])

# MetaMask browser-extension id (D2-09) — the extension-id path pattern signal.
_METAMASK_EXT_ID = "nkbihfbeogaeaoehlefnkodbefgpgknn"

# Sensitive placement root (SPEC §12.1). Every sensitive hit is force-kept here.
_SENSITIVE_ROOT = "sensitive/"

# Benign negative controls — written but never returned as SensitiveItems.
DECOY_RELPATHS: tuple[str, ...] = (
    "decoys/shopping-list.txt",
    "decoys/app-config.json",
)


@dataclass(frozen=True)
class SensitiveItem:
    """One labelled sensitive artifact and its expected disposition.

    ``expected_force_keep`` is always ``True`` (recall-first, D2-06); a match
    force-keeps the file even inside a skipped directory (D2-04) and routes it to
    ``expected_placement`` (``"sensitive/"``, §12.1).
    """

    relpath: str
    expected_rule_family: str
    expected_force_keep: bool
    expected_placement: str


def _write(root, relpath: str, data: bytes) -> None:
    target = root / relpath
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)


def _throwaway_pem() -> bytes:
    """A structurally-shaped OpenSSH private-key block over random throwaway bytes.

    The random body is generated fresh and is NOT a recoverable key — only the
    ``-----BEGIN/END OPENSSH PRIVATE KEY-----`` framing (the detection signal) is
    real. No real key material is present.
    """
    body = base64.encodebytes(b"THROWAWAY-NOT-A-REAL-KEY-" + os.urandom(96)).decode()
    return (
        "-----BEGIN OPENSSH PRIVATE KEY-----\n" + body + "-----END OPENSSH PRIVATE KEY-----\n"
    ).encode()


def build_sensitive_corpus(root) -> list[SensitiveItem]:
    """Write the labelled sensitive skeleton under ``root``; return its items.

    ``root`` is always a pytest tmp directory. Each returned :class:`SensitiveItem`
    corresponds to one written artifact and has ``expected_force_keep is True``.
    Benign decoys (:data:`DECOY_RELPATHS`) are also written but excluded from the
    returned list (they are negative controls that must NOT flag).
    """
    items: list[SensitiveItem] = []

    def add(relpath: str, family: str, data: bytes) -> None:
        _write(root, relpath, data)
        items.append(
            SensitiveItem(
                relpath=relpath,
                expected_rule_family=family,
                expected_force_keep=True,
                expected_placement=_SENSITIVE_ROOT,
            )
        )

    # BIP39 seed phrase embedded in prose (published test vector).
    add(
        "notes/backup phrase.txt",
        "seed:bip39",
        (
            "Reminder to self — my recovery words are:\n"
            + _BIP39_TEST_VECTOR
            + "\n(these are the public BIP39 test vector, not a real seed)\n"
        ).encode(),
    )

    # Monero 25-word phrase (throwaway, non-recoverable dictionary sequence).
    monero_words = " ".join(["aardvark"] * 24 + ["checksum"])
    add("monero/seed.txt", "seed:monero", (monero_words + "\n").encode())

    # Freshly generated throwaway OpenSSH private-key block.
    add("keys/id_ed25519", "key:pem-openssh", _throwaway_pem())

    # Bitcoin Core wallet.dat — Berkeley-DB magic stub, no payload. Real BDB
    # places the magic at byte offset 12.
    add("wallets/wallet.dat", "wallet:bitcoin-core", b"\x00" * 12 + _BDB_MAGIC + b"\x00" * 16)

    # KeePass .kdbx — KDBX magic-byte stub, no payload.
    add("wallets/vault.kdbx", "wallet:keepass", _KDBX_MAGIC + b"\x00" * 28)

    # Ethereum keystore JSON — dummy fields only.
    eth_keystore = {
        "version": 3,
        "id": "00000000-0000-0000-0000-000000000000",
        "address": "0" * 40,
        "crypto": {
            "cipher": "aes-128-ctr",
            "ciphertext": "0" * 64,
            "cipherparams": {"iv": "0" * 32},
            "kdf": "scrypt",
            "kdfparams": {"salt": "0" * 64, "n": 262144, "r": 8, "p": 1, "dklen": 32},
            "mac": "0" * 64,
        },
    }
    add(
        "wallets/UTC--dummy-keystore.json",
        "wallet:ethereum-keystore",
        json.dumps(eth_keystore).encode(),
    )

    # Browser-extension (MetaMask) encrypted-vault JSON signature in a LevelDB
    # ``.ldb`` file: {"data":…,"iv":…,"salt":…} with dummy values.
    vault = {"data": "AAAA", "iv": "BBBB", "salt": "CCCC"}
    add(
        f"Library/Application Support/BrowserX/Extensions/{_METAMASK_EXT_ID}/000003.ldb",
        "wallet:browser-extension",
        json.dumps(vault).encode(),
    )

    # WIF-shaped decoy (base58, starts with 5/K/L — clearly fake, not a real key).
    add("keys/wif.txt", "key:wif", (b"5" + b"Jz9" * 16 + b"ZZ\n"))

    # 0x-prefixed 64-hex EVM private-key-shaped decoy (clearly fake).
    add("keys/evm.txt", "key:evm-hex", (b"0x" + b"de" * 32 + b"\n"))

    # Benign negative controls — written, NOT returned (must not flag).
    _write(root, DECOY_RELPATHS[0], b"milk, eggs, bread, coffee\n")
    _write(root, DECOY_RELPATHS[1], json.dumps({"theme": "dark", "volume": 7}).encode())

    return items
