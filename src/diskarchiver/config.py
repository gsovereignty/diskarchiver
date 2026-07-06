"""Configuration layer (D-15/D-16).

One TOML file exposes the catalog path, drive-health threshold profiles, and
pipeline parameters. Researched defaults (B1/Q-1 health, B1/Q-6 pipeline) are
baked in so the tool runs with **no** config file present. The default location
is ``./diskarchiver.toml``; ``--config <path>`` overrides it (wired at the CLI
group). Explicit keys in the file overlay the baked defaults.
"""

from __future__ import annotations

import copy
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

DEFAULT_CONFIG_FILENAME = "diskarchiver.toml"
DEFAULT_CATALOG_PATH = "catalog.sqlite"

_MIB = 1024 * 1024

# B1/Q-1 researched drive-health defaults (validated against real drives in-phase).
_DEFAULT_HEALTH_PROFILES: dict[str, dict[str, Any]] = {
    "default": {  # rotational / flash: error-count dominated
        "single_read_timeout_s": 30,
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
    health_profiles: dict[str, dict[str, Any]] = field(
        default_factory=lambda: copy.deepcopy(_DEFAULT_HEALTH_PROFILES)
    )
    pipeline: dict[str, Any] = field(
        default_factory=lambda: copy.deepcopy(_DEFAULT_PIPELINE)
    )


def _overlay(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Shallow-per-section deep merge: override keys replace base keys."""
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = _overlay(result[key], value)
        else:
            result[key] = value
    return result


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
        if isinstance(data.get("health_profiles"), dict):
            cfg.health_profiles = _overlay(cfg.health_profiles, data["health_profiles"])
        if isinstance(data.get("pipeline"), dict):
            cfg.pipeline = _overlay(cfg.pipeline, data["pipeline"])

    return cfg
