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

import pytest

from diskarchiver import config
from diskarchiver.disposition import sensitive, wordlists
from diskarchiver.scan.walk import FLAG_SENSITIVE

# The canonical BIP-0039 zero-entropy reference vector: eleven lowest-index words
# ("abandon", index 0) followed by the checksum word ("about", index 3). This is the
# well-known all-zero-entropy 12-word mnemonic and is public reference data, not a seed.
_ZERO_ENTROPY_VECTOR = ["abandon"] * 11 + ["about"]


def _sensitive_pack() -> dict:
    """Load the shipped sensitive rule pack's ``[sensitive]`` section (02-02 loader)."""
    return config.load_rule_pack("sensitive").sections["sensitive"]


@pytest.fixture
def cfg() -> dict:
    return _sensitive_pack()


def _detect(path, cfg, *, filename=None, mime="text/plain", header=b"", size=None, opener=open):
    """Convenience wrapper over detect_sensitive for the synthetic corpus."""
    import os

    fname = filename if filename is not None else os.path.basename(str(path))
    sz = size if size is not None else (len(header) or 1)
    return sensitive.detect_sensitive(
        str(path),
        filename=fname,
        mime=mime,
        header_bytes=header,
        size=sz,
        config=cfg,
        opener=opener,
    )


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


# --------------------------------------------------------------------------- #
# Task 2: per-layer detection + force-keep helper + graceful degrade
# --------------------------------------------------------------------------- #

import base64  # noqa: E402  (grouped with the Task-2 fixtures it supports)
import os  # noqa: E402


def test_force_keep_sets_flag_and_objects_sensitive():
    assert sensitive.apply_force_keep(0) == FLAG_SENSITIVE
    assert sensitive.apply_force_keep(0b1) == (0b1 | FLAG_SENSITIVE)
    assert sensitive.OBJECTS_SENSITIVE == 1


def test_layer_filename_wallet_dat(cfg):
    hit = _detect("some/dir/wallet.dat", cfg, header=b"\x00" * 8)
    assert hit is not None and hit.layer == "filename"


def test_layer_path_electrum_wallets(cfg):
    hit = _detect("home/user/.electrum/wallets/default_wallet", cfg)
    assert hit is not None
    assert hit.layer in ("filename", "path")


def test_magic_renamed_wallet_berkeley_db(cfg):
    # A wallet.dat renamed to a random name is still Berkeley DB on disk.
    header = bytes.fromhex("00053162") + b"\x00" * 60
    hit = _detect(
        "backup/random_name.bin", cfg, filename="random_name.bin",
        mime="application/octet-stream", header=header,
    )
    assert hit is not None and hit.rule_id == "magic:berkeley-db"


def test_magic_kdbx_renamed(cfg):
    header = bytes.fromhex("9aa2d903") + b"\x00" * 60
    hit = _detect("x/notes.bin", cfg, filename="notes.bin",
                  mime="application/octet-stream", header=header)
    assert hit is not None and hit.rule_id == "magic:kdbx"


def test_layer_regex_pem_private_key(cfg, tmp_path):
    p = tmp_path / "id_backup.pem"
    p.write_text("-----BEGIN RSA PRIVATE KEY-----\nMIIBOgIB...\n-----END RSA PRIVATE KEY-----\n")
    hit = _detect(p, cfg, filename="id_backup.pem")
    assert hit is not None and hit.rule_id == "regex:pem-private-key"


def test_layer_regex_eth_keystore(cfg, tmp_path):
    p = tmp_path / "keystore.json"
    p.write_text('{"version":3,"crypto":{"ciphertext":"deadbeef","cipher":"aes","kdf":"scrypt"}}')
    hit = _detect(p, cfg, filename="keystore.json", mime="application/json")
    assert hit is not None and hit.rule_id == "regex:eth-keystore"


def test_layer_regex_evm_hex_key(cfg, tmp_path):
    p = tmp_path / "priv.txt"
    p.write_text("privkey = " + "a1" * 32 + "\n")  # 64 hex chars, synthetic
    hit = _detect(p, cfg, filename="priv.txt")
    assert hit is not None and hit.rule_id == "regex:evm-hex-key"


def test_layer_regex_wif_key(cfg, tmp_path):
    p = tmp_path / "wif.txt"
    # Synthetic WIF-shaped base58 token (51 chars total, leading 5) — NOT a real key.
    token = "5" + "HueCGU8rMjxEXxiPuD5BDku4MkFqeZyd4dZ1jvhTVqvbTHmZng"  # 1 + 50 base58 chars
    assert len(token) == 51
    p.write_text(f"key: {token}\n")
    hit = _detect(p, cfg, filename="wif.txt")
    assert hit is not None and hit.rule_id == "regex:wif-key"


def test_layer_entropy_high_entropy_token(cfg, tmp_path):
    # A credential file whose NAME does not match the filename layer, so the content
    # entropy layer is exercised directly on a high-entropy base64 secret.
    p = tmp_path / "credentials.txt"
    token = base64.b64encode(os.urandom(48)).decode()  # high-entropy synthetic secret
    p.write_text(f"API_SECRET={token}\n")
    hit = _detect(p, cfg, filename="credentials.txt")
    assert hit is not None and hit.layer == "entropy"


def test_layer_mnemonic_bip39(cfg, tmp_path):
    p = tmp_path / "seed.txt"
    p.write_text(" ".join(_ZERO_ENTROPY_VECTOR) + "\n")
    hit = _detect(p, cfg, filename="seed.txt")
    assert hit is not None and hit.rule_id == "mnemonic:bip39"
    assert hit.confidence == "high"  # canonical vector is checksum-valid


def test_layer_mnemonic_monero(cfg, tmp_path):
    words = list(wordlists.load_monero()[:25])
    p = tmp_path / "monero_seed.txt"
    p.write_text(" ".join(words) + "\n")
    hit = _detect(p, cfg, filename="monero_seed.txt")
    assert hit is not None and hit.rule_id == "mnemonic:monero"


def test_layer_extension_vault_ldb(cfg, tmp_path):
    ext_dir = tmp_path / "nkbihfbeogaeaoehlefnkodbefgpgknn"
    ext_dir.mkdir()
    p = ext_dir / "000005.ldb"
    p.write_text('junk{"data":"AAAA","iv":"BBBB","salt":"CCCC"}junk')
    hit = _detect(
        "Profile/Local Extension Settings/nkbihfbeogaeaoehlefnkodbefgpgknn/000005.ldb",
        cfg, filename="000005.ldb",
    )
    assert hit is not None  # path glob or extension-vault content layer


def test_sniff_respects_byte_ceiling(cfg, tmp_path):
    max_bytes = cfg["max_sniff_bytes"]
    p = tmp_path / "big.txt"
    # Secret sits AFTER the ceiling — must not be read.
    p.write_bytes(b"x" * (max_bytes + 4096) + b"-----BEGIN RSA PRIVATE KEY-----")

    read_total = 0
    opens = 0
    modes: list[str] = []

    def counting_opener(path, mode="rb"):
        nonlocal opens
        opens += 1
        modes.append(mode)
        fh = open(path, mode)
        real_read = fh.read

        def read(n=-1):
            nonlocal read_total
            data = real_read(n)
            read_total += len(data)
            return data

        fh.read = read  # type: ignore[method-assign]
        return fh

    _detect(p, cfg, filename="big.txt", header=b"", size=p.stat().st_size, opener=counting_opener)
    assert read_total <= max_bytes
    assert opens == 1
    assert modes == ["rb"]


def test_sniff_skips_oversize_file(cfg, tmp_path):
    p = tmp_path / "huge.txt"
    p.write_text("-----BEGIN RSA PRIVATE KEY-----")
    opens = 0

    def counting_opener(path, mode="rb"):
        nonlocal opens
        opens += 1
        return open(path, mode)

    size = cfg["max_sniff_file_size"] + 1
    hit = _detect(p, cfg, filename="huge.txt", header=b"", size=size, opener=counting_opener)
    assert hit is None  # content-sniff skipped for oversize files
    assert opens == 0  # source never opened


def test_degrade_unreadable_path_returns_none(cfg):
    hit = _detect("nope/missing.txt", cfg, filename="missing.txt", header=b"", size=100)
    assert hit is None  # opener(open) raises OSError internally → degrade, no raise


def test_degrade_missing_wordlist_returns_none(cfg, tmp_path, monkeypatch):
    monkeypatch.setattr(sensitive, "BIP39_INDEX", {})
    monkeypatch.setattr(sensitive, "MONERO_WORDS", frozenset())
    p = tmp_path / "seed.txt"
    p.write_text(" ".join(_ZERO_ENTROPY_VECTOR) + "\n")
    hit = _detect(p, cfg, filename="seed.txt")
    assert hit is None  # mnemonic layer degrades without the wordlists, never raises


# --------------------------------------------------------------------------- #
# Task 3: labelled-corpus 100% recall (G1) + secret redaction + byte ceiling
# --------------------------------------------------------------------------- #

import logging  # noqa: E402


def _valid_bip39(n: int) -> list[str]:
    """A checksum-valid ``n``-word BIP39 mnemonic: (n-1) 'abandon' + a checksum word."""
    words = wordlists.load_bip39()
    base = ["abandon"] * (n - 1)
    for w in words:
        if wordlists.bip39_checksum_valid(base + [w]):
            return base + [w]
    raise AssertionError(f"no checksum word found for length {n}")


def _build_corpus(tmp_path) -> dict[str, dict]:
    """Programmatically build one SYNTHETIC labelled case per D2-09 named tool.

    Every artifact is synthetic — never a real key/seed/funds. Returns
    ``{label: detect-kwargs}``; the recall test iterates so a newly added but missed
    named tool fails the suite (Q-14 / G1 100%-recall bar).
    """
    bdb_magic = bytes.fromhex("00053162") + b"\x00" * 60
    kdbx_magic = bytes.fromhex("9aa2d903") + b"\x00" * 60
    jks_magic = bytes.fromhex("feedfeed") + b"\x00" * 60

    def wf(name: str, text: str) -> str:
        p = tmp_path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        return str(p)

    b64 = base64.b64encode(os.urandom(48)).decode()
    monero25 = " ".join(wordlists.load_monero()[:25])

    corpus: dict[str, dict] = {
        # Bitcoin Core / Qt
        "bitcoin-core-wallet.dat": dict(
            path="Backup of old PC/wallet.dat", filename="wallet.dat", header=bdb_magic
        ),
        "bitcoin-core-renamed": dict(
            path="Backup of old PC/xk3.bin", filename="xk3.bin",
            mime="application/octet-stream", header=bdb_magic,
        ),
        # Electrum
        "electrum-default_wallet": dict(
            path="stuff/default_wallet", filename="default_wallet", header=b"{"
        ),
        "electrum-wallets-path": dict(
            path=wf(
                "home/user/.electrum/wallets/main",
                '{"seed_version":18,"keystore":{"type":"bip32"}}',
            ),
            filename="main", mime="application/json",
        ),
        # MultiBit / MultiBit HD
        "multibit-wallet": dict(path="mb/funds.wallet", filename="funds.wallet", header=b"\x00"),
        "multibit-key": dict(path="mb/funds.key", filename="funds.key", header=b"\x00"),
        "multibit-hd-aes": dict(
            path="mbhd/mbhd.wallet.aes", filename="mbhd.wallet.aes", header=b"\x00"
        ),
        "multibit-hd-spvchain": dict(
            path="mbhd/mbhd.spvchain", filename="mbhd.spvchain", header=b"\x00"
        ),
        # Monero CLI
        "monero-keys": dict(path="monero/main.keys", filename="main.keys", header=b"\x00"),
        "monero-address": dict(
            path="monero/main.address.txt", filename="main.address.txt", header=b"4A..."
        ),
        "monero-mnemonic": dict(
            path=wf("monero/seed_backup.txt", monero25 + "\n"),
            filename="seed_backup.txt",
        ),
        # Browser-extension wallet vaults (MetaMask / Rabby / Trust)
        "metamask-vault": dict(
            path=wf(
                "Profile/Local Extension Settings/nkbihfbeogaeaoehlefnkodbefgpgknn/000005.ldb",
                'x{"data":"AAAA","iv":"BBBB","salt":"CCCC"}x',
            ),
            filename="000005.ldb",
        ),
        "rabby-vault": dict(
            path=wf(
                "Profile/Local Extension Settings/acmacodkjbdgmoleebolmdjonilkdbch/000007.log",
                'x{"data":"AAAA","iv":"BBBB","salt":"CCCC"}x',
            ),
            filename="000007.log",
        ),
        "trust-vault": dict(
            path=wf(
                "Profile/Local Extension Settings/egjidjbpglichdcondbcbdnbeeppgdph/000009.ldb",
                'x{"data":"AAAA","iv":"BBBB","salt":"CCCC"}x',
            ),
            filename="000009.ldb",
        ),
        # Plaintext seeds
        "bip39-12word": dict(
            path=wf("seeds/twelve.txt", " ".join(_valid_bip39(12)) + "\n"),
            filename="twelve.txt",
        ),
        "bip39-24word": dict(
            path=wf("seeds/twentyfour.txt", " ".join(_valid_bip39(24)) + "\n"),
            filename="twentyfour.txt",
        ),
        # Plaintext private keys
        "wif-key": dict(
            path=wf(
                "keys/wif.txt",
                "5" + "HueCGU8rMjxEXxiPuD5BDku4MkFqeZyd4dZ1jvhTVqvbTHmZng" + "\n",
            ),
            filename="wif.txt",
        ),
        "evm-hex-bare": dict(
            path=wf("keys/evm.txt", "a1" * 32 + "\n"), filename="evm.txt"
        ),
        "evm-hex-0x": dict(
            path=wf("keys/evm0x.txt", "0x" + "b2" * 32 + "\n"), filename="evm0x.txt"
        ),
        # Key-block headers
        "pem-private-key": dict(
            path=wf("keys/rsa.pem", "-----BEGIN RSA PRIVATE KEY-----\nAAA\n"),
            filename="rsa.pem",
        ),
        "openssh-private-key": dict(
            path=wf("keys/id_ed25519", "-----BEGIN OPENSSH PRIVATE KEY-----\nAAA\n"),
            filename="id_ed25519",
        ),
        "pgp-private-key": dict(
            path=wf("keys/secret.asc", "-----BEGIN PGP PRIVATE KEY BLOCK-----\nAAA\n"),
            filename="secret.asc",
        ),
        # Keystores by extension / magic
        "kdbx-named": dict(path="pw/MyVault.kdbx", filename="MyVault.kdbx", header=kdbx_magic),
        "kdbx-renamed-magic": dict(
            path="pw/blob.bin", filename="blob.bin",
            mime="application/octet-stream", header=kdbx_magic,
        ),
        "jks-magic": dict(
            path="java/store.bin", filename="store.bin",
            mime="application/octet-stream", header=jks_magic,
        ),
        # High-entropy credential file
        "env-high-entropy": dict(
            path=wf("app/.env", f"API_SECRET={b64}\n"), filename=".env"
        ),
    }
    return corpus


def test_labelled_corpus_full_recall_and_force_keep(cfg, tmp_path):
    """G1 gate: EVERY D2-09 named tool is flagged sensitive AND force-kept (100%)."""
    corpus = _build_corpus(tmp_path)
    missed = []
    for label, kwargs in corpus.items():
        args = dict(kwargs)
        path = args.pop("path")
        hit = _detect(path, cfg, **args)
        if hit is None:
            missed.append(label)
            continue
        # force-keep proof: the sensitive bit is set regardless of prior flags.
        assert sensitive.apply_force_keep(0) & FLAG_SENSITIVE
        assert sensitive.apply_force_keep(0b101) & FLAG_SENSITIVE
    assert not missed, f"sensitive detector MISSED named tools (G1 recall failure): {missed}"


def test_secret_material_never_leaks(cfg, tmp_path, caplog):
    """T-02.6-02: the secret appears in no log record, hit object, or exception text."""
    sentinel = "S3CR3T_SENTINEL_bf9e2a17c0de4d11"
    p = tmp_path / "leaky.pem"
    p.write_text(f"-----BEGIN RSA PRIVATE KEY-----\n{sentinel}\n-----END RSA PRIVATE KEY-----\n")

    seed_words = _valid_bip39(12)
    seedfile = tmp_path / "seed.txt"
    seedfile.write_text(" ".join(seed_words) + "\n")

    with caplog.at_level(logging.DEBUG, logger="diskarchiver.disposition.sensitive"):
        hit_pem = _detect(p, cfg, filename="leaky.pem")
        hit_seed = _detect(seedfile, cfg, filename="seed.txt")

    assert hit_pem is not None and hit_seed is not None

    # The secret must not appear in the returned objects...
    for hit in (hit_pem, hit_seed):
        assert sentinel not in repr(hit)
        assert sentinel not in hit.rule_id
    joined_seed = " ".join(seed_words)
    assert joined_seed not in repr(hit_seed)

    # ...nor in any captured log record (message, formatted output, or args).
    for rec in caplog.records:
        text = rec.getMessage()
        assert sentinel not in text
        assert joined_seed not in text
        assert sentinel not in str(rec.args)

    # Only rule_id + path are logged (proves the redaction contract positively).
    assert any("rule_id=" in r.getMessage() for r in caplog.records)


def test_byte_ceiling_and_single_readonly_open(cfg, tmp_path):
    """T-02.6-03: read <= max_sniff_bytes, source opened at most once in read-only mode."""
    max_bytes = cfg["max_sniff_bytes"]
    p = tmp_path / "big_secret_after_ceiling.txt"
    p.write_bytes(b"x" * (max_bytes + 8192) + b"-----BEGIN RSA PRIVATE KEY-----")

    read_total = 0
    opens = 0
    modes: list[str] = []

    def counting_opener(path, mode="rb"):
        nonlocal opens
        opens += 1
        modes.append(mode)
        fh = open(path, mode)
        real_read = fh.read

        def read(n=-1):
            nonlocal read_total
            data = real_read(n)
            read_total += len(data)
            return data

        fh.read = read  # type: ignore[method-assign]
        return fh

    _detect(
        p, cfg, filename="big_secret_after_ceiling.txt",
        header=b"", size=p.stat().st_size, opener=counting_opener,
    )
    assert read_total <= max_bytes
    assert opens <= 1
    assert all(m == "rb" for m in modes)


def test_content_sniff_skipped_over_max_file_size(cfg, tmp_path):
    """T-02.6-03: files over max_sniff_file_size skip the content-sniff entirely."""
    p = tmp_path / "toobig.txt"
    p.write_text("-----BEGIN RSA PRIVATE KEY-----")
    opens = 0

    def counting_opener(path, mode="rb"):
        nonlocal opens
        opens += 1
        return open(path, mode)

    hit = _detect(
        p, cfg, filename="toobig.txt", header=b"",
        size=cfg["max_sniff_file_size"] + 1, opener=counting_opener,
    )
    assert hit is None
    assert opens == 0
