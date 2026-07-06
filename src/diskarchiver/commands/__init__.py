"""M0 command implementations (D-01 flat verbs): register / attach / scan / status.

Each verb is a plain ``run(config_path, ...)`` function returning a list of output
lines (the ``cli`` layer echoes them) and raising :class:`click.ClickException`
on user error (non-zero exit). Every command loads its catalog/config from the
CLI ``--config`` override (D-16/B3) via :func:`open_catalog`, and resolves the
Platform adapter lazily via :func:`resolve_platform` so it honors the current OS
adapter (and test monkeypatching).
"""

from __future__ import annotations

import os
import re
import sqlite3

from .. import config as config_mod
from ..catalog import db, migrations


def open_catalog(config_path: str | None) -> tuple[config_mod.Config, sqlite3.Connection]:
    """Load config (honoring ``--config``), ensure the catalog exists, return both."""
    cfg = config_mod.load(config_path)
    parent = os.path.dirname(os.path.abspath(cfg.catalog_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    conn = db.connect(cfg.catalog_path)
    migrations.apply(conn)
    return cfg, conn


def resolve_platform():
    """Return the current Platform adapter (resolved at call time, DD-11)."""
    from diskarchiver import platform as platform_pkg

    return platform_pkg.get_platform()


def slugify(*parts: str | None) -> str:
    """Build a lowercase, hyphen-separated slug from label + media class (D-03)."""
    text = "-".join(p for p in parts if p)
    text = re.sub(r"[^a-z0-9]+", "-", text.lower())
    text = re.sub(r"-+", "-", text).strip("-")
    return text or "drive"


def slug_taken(conn: sqlite3.Connection, slug: str) -> bool:
    """True if ``slug`` is already used by a device (uniqueness check, D-03/B4)."""
    return conn.execute("SELECT 1 FROM devices WHERE slug=?", (slug,)).fetchone() is not None


def unique_slug(conn: sqlite3.Connection, base: str) -> str:
    """Return ``base`` or the first ``base-N`` suffix free of collision."""
    if not slug_taken(conn, base):
        return base
    n = 2
    while slug_taken(conn, f"{base}-{n}"):
        n += 1
    return f"{base}-{n}"
