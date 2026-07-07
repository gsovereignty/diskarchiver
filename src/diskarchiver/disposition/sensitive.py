"""FR-S11 sensitive-material detector — the most G1-critical detector in M1.

A layered, recall-first Tier-1 engine that flags cryptocurrency wallets, seed phrases,
private keys, and credential material so they can NEVER be silently skipped and lost at
drive retirement (G1). A false negative is a permanent, irrecoverable loss of a user's
funds/secrets, so every layer biases hard toward over-flagging (D2-06).

Detection layers, evaluated in recall order (short-circuit on first hit):

  1. filename  — exact names + globs (``wallet.dat``, ``default_wallet``, ``*.keys`` …)
  2. path      — path globs incl. the three browser-extension local-storage dirs
  3. magic     — Berkeley DB / KDBX / JKS signatures over the M0 header bytes (catches a
                 ``wallet.dat`` renamed to a random name — no re-read, D2-07)
  4. content-sniff (gated by type + size ceiling, bounded to ``max_sniff_bytes``):
       regex   — PEM/OPENSSH/PGP key blocks, Ethereum keystore, WIF, EVM 64-hex
       extid   — browser-extension encrypted-vault JSON ({data,iv,salt}) in .ldb/.log
       entropy — high-entropy base64/hex tokens; whole-file encrypted-container verdict
       bip39   — a contiguous run of 12/15/18/21/24 list-words (checksum → high conf)
       monero  — a contiguous run of 25 Monero list-words

Security posture (T-02.6-02, ASVS V7): the matched secret bytes / seed words / key
material NEVER cross outward. :class:`SensitiveHit` carries only a stable ``rule_id``,
``layer``, and coarse ``confidence`` — never the secret. The module logger emits only
``rule_id`` + ``path`` at debug level. The source is opened read-only ("rb") at most
once (T-02.6-03/04, G2). Every layer degrades to ``None`` on error — a missing wordlist,
an unreadable file, or a malformed regex NEVER raises out of :func:`detect_sensitive`.

The DB write of ``objects.sensitive=1`` + ``files.flags|=FLAG_SENSITIVE`` is downstream
(02-12 ``capture`` / 02-13 ``ingest`` through the single ``CatalogWriter``); this module
only detects and exposes :func:`apply_force_keep` + :data:`OBJECTS_SENSITIVE`.
"""

from __future__ import annotations

import logging
import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from fnmatch import fnmatch
from typing import Any

from ..scan.walk import FLAG_SENSITIVE
from .wordlists import BIP39_INDEX, MONERO_WORDS, bip39_checksum_valid

_log = logging.getLogger(__name__)

#: The value 02-12 / 02-13 persist into ``objects.sensitive`` on a hit (D2-04).
OBJECTS_SENSITIVE = 1

#: A word token for the mnemonic layer: a lowercase ASCII-alpha run.
_WORD_RE = re.compile(r"[a-z]+")
#: base64 / hex token candidates for the entropy layer.
_B64_TOKEN_RE = re.compile(rb"[A-Za-z0-9+/]{20,}={0,2}")
_HEX_TOKEN_RE = re.compile(rb"[0-9a-fA-F]{20,}")


@dataclass(frozen=True)
class SensitiveHit:
    """A sensitive-material match. Carries NO secret material (T-02.6-02).

    Only a stable ``rule_id`` (e.g. ``"magic:berkeley-db"``, ``"regex:pem-private-key"``,
    ``"mnemonic:bip39"``, ``"extid:metamask-vault"``), the detection ``layer``, and a
    coarse ``confidence`` ("low" / "medium" / "high"). The matched bytes/words/key are
    never stored here.
    """

    rule_id: str
    layer: str
    confidence: str


def apply_force_keep(flags: int) -> int:
    """Return ``flags`` with the FLAG_SENSITIVE bit set (the D2-04 keep override)."""
    return flags | FLAG_SENSITIVE


# --------------------------------------------------------------------------- #
# Layer 1 & 2: filename / path (catalog data only — no read)
# --------------------------------------------------------------------------- #


def _match_filename(filename: str, cfg: dict) -> SensitiveHit | None:
    names = cfg.get("filenames", {})
    if not isinstance(names, dict):
        return None
    for exact in names.get("exact", []) or []:
        if isinstance(exact, str) and filename == exact:
            return SensitiveHit(f"filename:{exact}", "filename", "high")
    for glob in names.get("globs", []) or []:
        if isinstance(glob, str) and fnmatch(filename, glob):
            return SensitiveHit(f"filename:{glob}", "filename", "high")
    return None


def _match_path(path: str, cfg: dict) -> SensitiveHit | None:
    paths = cfg.get("paths", {})
    if not isinstance(paths, dict):
        return None
    norm = path.replace("\\", "/")
    for glob in paths.get("globs", []) or []:
        if isinstance(glob, str) and fnmatch(norm, glob):
            return SensitiveHit(f"path:{glob}", "path", "high")
    return None


# --------------------------------------------------------------------------- #
# Layer 3: magic bytes (M0 header_bytes — no re-read; catches renamed wallets)
# --------------------------------------------------------------------------- #


def _match_magic(header_bytes: bytes, cfg: dict) -> SensitiveHit | None:
    magic = cfg.get("magic", {})
    if not isinstance(magic, dict) or not header_bytes:
        return None
    for label, hexsig in magic.items():
        if not isinstance(hexsig, str):
            continue
        try:
            sig = bytes.fromhex(hexsig)
        except ValueError:
            continue
        if sig and header_bytes[: len(sig)] == sig:
            return SensitiveHit(f"magic:{label}", "magic", "high")
    return None


# --------------------------------------------------------------------------- #
# Bounded, read-only, single-touch content sniff (T-02.6-03/04)
# --------------------------------------------------------------------------- #


def _type_gate_admits(filename: str, mime: str | None, cfg: dict) -> bool:
    gate = cfg.get("sniff_types", {})
    if not isinstance(gate, dict):
        return False
    if mime:
        for prefix in gate.get("mime_prefixes", []) or []:
            if isinstance(prefix, str) and mime.startswith(prefix):
                return True
    low = filename.lower()
    for ext in gate.get("extensions", []) or []:
        if isinstance(ext, str) and (low.endswith(ext.lower()) or low == ext.lower()):
            return True
    return False


def _sniff(
    path: str,
    header_bytes: bytes,
    size: int,
    cfg: dict,
    opener: Callable[..., Any],
) -> bytes | None:
    """Return at most ``max_sniff_bytes`` of leading content, or None on error.

    Reuses ``header_bytes`` when they already cover the ceiling; otherwise opens the
    source read-only ("rb") exactly once and reads ``max_sniff_bytes``. The type gate
    and ``max_sniff_file_size`` ceiling are enforced by the caller BEFORE this runs, so
    the source is never opened for oversized/ineligible files.
    """
    max_bytes = int(cfg.get("max_sniff_bytes", 65536))
    if len(header_bytes) >= max_bytes:
        return header_bytes[:max_bytes]
    try:
        with opener(path, "rb") as fh:
            return fh.read(max_bytes)
    except OSError:
        return None


# --------------------------------------------------------------------------- #
# Layer 4 sub-layers: regex / extension-id vault / entropy / mnemonic
# --------------------------------------------------------------------------- #


def _match_regex(buffer: bytes, cfg: dict) -> SensitiveHit | None:
    patterns = cfg.get("regex", {})
    if not isinstance(patterns, dict):
        return None
    try:
        text = buffer.decode("latin-1")
    except (UnicodeDecodeError, AttributeError):
        return None
    for label, pattern in patterns.items():
        if not isinstance(pattern, str):
            continue
        try:
            if re.search(pattern, text):
                return SensitiveHit(f"regex:{label}", "regex", "high")
        except re.error:
            _log.debug("sensitive: malformed regex rule_id=regex:%s path=%s", label, "<cfg>")
            continue
    return None


def _match_extension_vault(
    path: str, filename: str, buffer: bytes, cfg: dict
) -> SensitiveHit | None:
    ext_cfg = cfg.get("extension_ids", {})
    if not isinstance(ext_cfg, dict):
        return None
    vault_exts = ext_cfg.get("vault_file_extensions", []) or []
    low = filename.lower()
    if not any(isinstance(e, str) and low.endswith(e.lower()) for e in vault_exts):
        return None
    signature = ext_cfg.get("vault_signature")
    norm = path.replace("\\", "/")
    for name, ext_id in ext_cfg.items():
        if name in ("vault_signature", "vault_file_extensions") or not isinstance(ext_id, str):
            continue
        if ext_id in norm:
            if isinstance(signature, str):
                try:
                    if re.search(signature, buffer.decode("latin-1")):
                        return SensitiveHit(f"extid:{name}-vault", "extension-id", "high")
                except (re.error, UnicodeDecodeError):
                    pass
            # Present under a known wallet-extension id even without a parseable vault
            # signature: over-flag (D2-06) — the byte fragment may still hold key material.
            return SensitiveHit(f"extid:{name}", "extension-id", "medium")
    return None


def _shannon_bits_per_unit(counts: dict, total: int) -> float:
    if total <= 0:
        return 0.0
    entropy = 0.0
    for c in counts.values():
        p = c / total
        entropy -= p * math.log2(p)
    return entropy


def _token_entropy(token: bytes) -> float:
    counts: dict[int, int] = {}
    for b in token:
        counts[b] = counts.get(b, 0) + 1
    return _shannon_bits_per_unit(counts, len(token))


def _match_entropy(buffer: bytes, size: int, cfg: dict) -> SensitiveHit | None:
    ent = cfg.get("entropy", {})
    if not isinstance(ent, dict):
        return None
    min_len = int(ent.get("min_token_length", 20))
    b64_floor = float(ent.get("base64_bits_per_char", 3.5))
    hex_floor = float(ent.get("hex_bits_per_char", 2.5))

    for m in _HEX_TOKEN_RE.finditer(buffer):
        tok = m.group()
        if len(tok) >= min_len and _token_entropy(tok) >= hex_floor:
            return SensitiveHit("entropy:hex-token", "entropy", "low")
    for m in _B64_TOKEN_RE.finditer(buffer):
        tok = m.group()
        if len(tok) >= min_len and _token_entropy(tok) >= b64_floor:
            return SensitiveHit("entropy:base64-token", "entropy", "low")

    # Whole-file "encrypted container, review" heuristic.
    file_floor = float(ent.get("file_bits_per_byte", 7.9))
    block = int(ent.get("file_size_block", 512))
    if buffer and block > 0 and size > 0 and size % block == 0:
        counts: dict[int, int] = {}
        for b in buffer:
            counts[b] = counts.get(b, 0) + 1
        if _shannon_bits_per_unit(counts, len(buffer)) >= file_floor:
            return SensitiveHit("entropy:encrypted-container", "entropy", "low")
    return None


def _match_mnemonic(buffer: bytes, cfg: dict) -> SensitiveHit | None:
    mnem = cfg.get("mnemonic", {})
    if not isinstance(mnem, dict):
        return None
    try:
        text = buffer.decode("latin-1").lower()
    except (UnicodeDecodeError, AttributeError):
        return None
    tokens = _WORD_RE.findall(text)
    if not tokens:
        return None

    bip_lengths = sorted(
        {int(x) for x in mnem.get("bip39_lengths", []) if isinstance(x, int)},
        reverse=True,
    )
    if BIP39_INDEX and bip_lengths:
        in_list = [t in BIP39_INDEX for t in tokens]
        for length in bip_lengths:
            for i in range(len(tokens) - length + 1):
                if all(in_list[i : i + length]):
                    window = tokens[i : i + length]
                    if bip39_checksum_valid(window):
                        return SensitiveHit("mnemonic:bip39", "mnemonic", "high")
                    return SensitiveHit("mnemonic:bip39", "mnemonic", "medium")

    mon_len = int(mnem.get("monero_length", 25))
    if MONERO_WORDS and mon_len > 0 and len(tokens) >= mon_len:
        in_mon = [t in MONERO_WORDS for t in tokens]
        for i in range(len(tokens) - mon_len + 1):
            if all(in_mon[i : i + mon_len]):
                return SensitiveHit("mnemonic:monero", "mnemonic", "medium")
    return None


# --------------------------------------------------------------------------- #
# Public entry point
# --------------------------------------------------------------------------- #


def detect_sensitive(
    path: str,
    *,
    filename: str,
    mime: str | None,
    header_bytes: bytes,
    size: int,
    config: dict,
    opener: Callable[..., Any] = open,
) -> SensitiveHit | None:
    """Return a :class:`SensitiveHit` if ``path`` holds sensitive material, else None.

    ``config`` is the ``[sensitive]`` section dict of the rule pack (02-02 loader).
    ``filename``/``path``/``header_bytes``/``mime``/``size`` all come from M0 catalog
    data (no re-read for the first three layers). The content-sniff layer opens the
    source read-only at most once, bounded to ``max_sniff_bytes`` and gated on the type
    allow-list + ``max_sniff_file_size`` ceiling. NEVER raises and NEVER logs a secret.
    """
    if not isinstance(config, dict):
        return None
    try:
        hit = (
            _match_filename(filename, config)
            or _match_path(path, config)
            or _match_magic(header_bytes, config)
        )
        if hit is None:
            hit = _content_layers(path, filename, mime, header_bytes, size, config, opener)
    except Exception:  # defence-in-depth: a layer bug must never abort the pass (D2-06)
        _log.debug("sensitive: layer error path=%s", path)
        return None

    if hit is not None:
        _log.debug("sensitive: hit rule_id=%s layer=%s path=%s", hit.rule_id, hit.layer, path)
    return hit


def _content_layers(
    path: str,
    filename: str,
    mime: str | None,
    header_bytes: bytes,
    size: int,
    cfg: dict,
    opener: Callable[..., Any],
) -> SensitiveHit | None:
    """Run the gated content-sniff sub-layers (regex → vault → entropy → mnemonic)."""
    max_file = int(cfg.get("max_sniff_file_size", 1048576))
    if size > max_file:
        return None  # size-ceiling gate: never open oversized files
    if not _type_gate_admits(filename, mime, cfg):
        return None  # type gate: filename/magic layers only for everything else

    buffer = _sniff(path, header_bytes, size, cfg, opener)
    if not buffer:
        return None

    return (
        _match_regex(buffer, cfg)
        or _match_extension_vault(path, filename, buffer, cfg)
        or _match_entropy(buffer, size, cfg)
        or _match_mnemonic(buffer, cfg)
    )
