"""Configuration layer (D-15/D-16).

One TOML file exposes the catalog path, drive-health threshold profiles, and
pipeline parameters. Researched defaults (B1/Q-1 health, B1/Q-6 pipeline) are
baked in so the tool runs with **no** config file present. The default location
is ``./diskarchiver.toml``; ``--config <path>`` overrides it (wired at the CLI
group). Explicit keys in the file overlay the baked defaults.
"""

from __future__ import annotations

import copy
import io
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import blake3

DEFAULT_CONFIG_FILENAME = "diskarchiver.toml"
DEFAULT_CATALOG_PATH = "catalog.sqlite"

#: Directory holding the shipped rule packs (``config/<name>.toml``), anchored at
#: the repo root so the loader finds them regardless of the process cwd (D2-22).
_DEFAULT_RULE_PACK_DIR = Path(__file__).resolve().parents[2] / "config"

_MIB = 1024 * 1024

# B1/Q-1 researched drive-health defaults (validated against real drives in-phase).
_DEFAULT_HEALTH_PROFILES: dict[str, dict[str, Any]] = {
    "default": {  # rotational / flash: error-count + graduated retry-storm
        "single_read_timeout_s": 300,  # catastrophic single hang still trips immediately
        "slow_read_threshold_s": 30,  # a read slower than this is "slow"
        "consecutive_slow_reads_halt": 5,  # 5 slow reads in a row => retry-storm halt
        "consecutive_error_halt": 5,
        "media_kinds": ["rotational", "flash"],
    },
    "optical": {  # latency / timeout dominated retry-storm detection (G-24)
        "single_sector_timeout_s": 60,
        "slow_read_threshold_s": 30,
        "consecutive_slow_reads_halt": 3,
        "exclude_correctable_retries": True,
        "media_kinds": ["optical"],
    },
}

# B1/Q-6 researched pipeline defaults.
_DEFAULT_PIPELINE: dict[str, Any] = {
    "read_buffer_bytes": 128 * _MIB,
    "batch_rows": 500,
    "batch_seconds": 5.0,
    "blake3_multithread_cutoff_bytes": 8 * _MIB,
    "flash_readers": 4,
}


@dataclass
class Config:
    """Resolved runtime configuration."""

    catalog_path: str = DEFAULT_CATALOG_PATH
    #: The runtime destination root (staging/ + INGEST/ + archive/ on one
    #: filesystem, DD-3/FR-I8). ``None`` when unconfigured — capture then runs
    #: index-only (FR-I5), deferring the CAS tee to a later ``ingest --pending``.
    destination: str | None = None
    health_profiles: dict[str, dict[str, Any]] = field(
        default_factory=lambda: copy.deepcopy(_DEFAULT_HEALTH_PROFILES)
    )
    pipeline: dict[str, Any] = field(
        default_factory=lambda: copy.deepcopy(_DEFAULT_PIPELINE)
    )
    #: Tier-2 LLM provider selection + endpoint (NFR-11). Loaded from the ``[llm]``
    #: TOML table via the same ``_overlay`` merge ``pipeline`` uses. Baked default
    #: is empty: the real defaults live in the rule packs / pilot-tuned config, and
    #: ``get_provider`` reads ``config.llm['provider']`` from here.
    llm: dict[str, Any] = field(default_factory=dict)
    #: Tier-2 classification tuning (placement excerpt size, D3-11 thresholds).
    #: Loaded from the ``[classify]`` TOML table via the same ``_overlay`` merge.
    classify: dict[str, Any] = field(default_factory=dict)
    #: Optional, DE-SCOPABLE vision slice (D3-08 / FR-S10 + FR-C6). Loaded from the
    #: ``[vision]`` TOML table via the same ``_overlay`` merge. Baked default is
    #: EMPTY ⇒ ``enabled`` is falsey ⇒ the whole slice is inert unless the user
    #: explicitly turns it on; disabling it leaves the rest of Phase 3 untouched.
    vision: dict[str, Any] = field(default_factory=dict)
    #: The ``[scan]`` table (e.g. ``exclude = ['.bitcoin', '*.dmg']``). Loaded via
    #: the same ``_overlay`` merge. ``exclude`` lists path-exclusion patterns that
    #: are skipped from byte-reading/hashing but still enumerated + recorded as an
    #: explicit exclusion (G1); CLI ``--exclude`` patterns EXTEND this list.
    scan: dict[str, Any] = field(default_factory=dict)


def _overlay(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Shallow-per-section deep merge: override keys replace base keys."""
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _overlay(result[key], value)
        else:
            result[key] = value
    return result


class RulePackError(Exception):
    """A rule pack could not be loaded (missing, unreadable, or malformed).

    Rule packs (junk/bundles, FR-S6/FR-S7) are load-bearing correctness inputs:
    a silent empty junk pack would stage garbage and a silent empty bundle pack
    would defeat FR-S7 atomicity. The loader therefore **fails closed** (T-02-01)
    — it raises this rather than ever returning an empty ``sections`` dict. This
    is the deliberate inverse of the graceful-degrade posture used for optional
    platform capability probes.
    """


@dataclass(frozen=True)
class RulePack:
    """A parsed, versioned rule pack.

    ``version`` (from the pack's top-level ``version`` key, default 0) and
    ``content_hash`` (a stable BLAKE3 hex digest of the raw file bytes) let
    disposition consumers record exactly which rule revision was applied into
    the catalog. ``sections`` holds every remaining top-level table/array.
    """

    name: str
    version: int
    content_hash: str
    sections: dict[str, Any]


def _parse_pack_bytes(name: str, path: Path) -> dict[str, Any]:
    """Read + parse a TOML pack, re-raising every failure as ``RulePackError``.

    Fail-closed (T-02-01): ``FileNotFoundError`` / ``tomllib.TOMLDecodeError`` /
    ``OSError`` are wrapped, never swallowed into an empty dict.
    """
    try:
        raw = path.read_bytes()
        data = tomllib.load(io.BytesIO(raw))
    except FileNotFoundError as exc:
        raise RulePackError(f"rule pack '{name}' not found at {path}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise RulePackError(f"rule pack '{name}' at {path} is malformed TOML: {exc}") from exc
    except OSError as exc:
        raise RulePackError(f"rule pack '{name}' at {path} is unreadable: {exc}") from exc
    # Attach the raw bytes so the caller can hash them without a second read.
    data["__raw_bytes__"] = raw
    return data


def load_rule_pack(
    name: str,
    *,
    config_dir: Path | None = None,
    overlay_path: Path | None = None,
) -> RulePack:
    """Load a versioned rule pack ``<config_dir>/<name>.toml`` (D2-22, FR-S6/S7).

    Mirrors :func:`load`/:func:`_overlay`: the shipped pack is parsed via stdlib
    ``tomllib`` and, if ``overlay_path`` exists, a user overlay is deep-merged over
    it (override keys replace base keys per section). Surfaces ``version`` (default
    0) and a stable BLAKE3 ``content_hash`` of the raw shipped bytes for catalog
    versioning.

    **Fails closed (T-02-01):** a missing or malformed pack raises
    :class:`RulePackError`; the loader NEVER returns an empty ``sections`` dict.
    """
    base_dir = _DEFAULT_RULE_PACK_DIR if config_dir is None else Path(config_dir)
    pack_path = base_dir / f"{name}.toml"

    data = _parse_pack_bytes(name, pack_path)
    raw = data.pop("__raw_bytes__")
    content_hash = blake3.blake3(raw).hexdigest()
    version = int(data.pop("version", 0))
    sections: dict[str, Any] = data

    if overlay_path is not None:
        overlay = Path(overlay_path)
        if overlay.is_file():
            overlay_data = _parse_pack_bytes(f"{name} overlay", overlay)
            overlay_data.pop("__raw_bytes__", None)
            overlay_data.pop("version", None)
            sections = _overlay(sections, overlay_data)

    return RulePack(
        name=name,
        version=version,
        content_hash=content_hash,
        sections=sections,
    )


def load(path: str | None = None) -> Config:
    """Load configuration, overlaying an optional TOML file onto baked defaults.

    * ``path`` given  → read that file (overlay onto defaults).
    * ``path`` None   → read ``./diskarchiver.toml`` if it exists, else defaults.
    """
    cfg = Config()

    if path is not None:
        toml_path: Path | None = Path(path)
    else:
        default_path = Path.cwd() / DEFAULT_CONFIG_FILENAME
        toml_path = default_path if default_path.is_file() else None

    if toml_path is not None and toml_path.is_file():
        with toml_path.open("rb") as fh:
            data = tomllib.load(fh)
        if "catalog_path" in data:
            cfg.catalog_path = str(data["catalog_path"])
        if data.get("destination") is not None:
            cfg.destination = str(data["destination"])
        if isinstance(data.get("health_profiles"), dict):
            cfg.health_profiles = _overlay(cfg.health_profiles, data["health_profiles"])
        if isinstance(data.get("pipeline"), dict):
            cfg.pipeline = _overlay(cfg.pipeline, data["pipeline"])
        # The [llm] / [classify] tables ride the SAME single loader + _overlay
        # merge as pipeline — no parallel parsing path, no second whitelist.
        if isinstance(data.get("llm"), dict):
            cfg.llm = _overlay(cfg.llm, data["llm"])
        if isinstance(data.get("classify"), dict):
            cfg.classify = _overlay(cfg.classify, data["classify"])
        if isinstance(data.get("vision"), dict):
            cfg.vision = _overlay(cfg.vision, data["vision"])
        if isinstance(data.get("scan"), dict):
            cfg.scan = _overlay(cfg.scan, data["scan"])

    return cfg
