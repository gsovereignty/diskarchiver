"""Shared pytest fixtures for diskarchiver.

Fixtures here are deliberately decoupled from not-yet-written modules where
possible: ``fake_platform`` is duck-typed (no import of ``platform.base``) so it
is stable across the walking-skeleton plans, and ``tmp_catalog`` imports the
catalog module lazily inside the fixture body so merely *defining* it never
breaks collection before the catalog module exists.
"""

from __future__ import annotations

import contextlib
import os
import types
import unicodedata
from pathlib import Path

import pytest
from click.testing import CliRunner

# A file larger than the §11.1 / B5 8 MiB multithread cutoff, so the scan
# pipeline exercises the multithreaded hash path.
LARGE_FILE_BYTES = 9 * 1024 * 1024


@pytest.fixture
def cli_runner() -> CliRunner:
    """A click ``CliRunner`` for invoking the CLI in-process."""
    return CliRunner()


@pytest.fixture
def synthetic_tree(tmp_path: Path) -> Path:
    """A synthetic source tree exercising the walk edge cases (FR-S1).

    Contains: mixed-size regular files (one > 8 MiB), a subdirectory, an
    NFD-normalized filename (HFS+ decomposition, G-4), a valid symlink, and a
    broken symlink. Returns the tree root.
    """
    root = tmp_path / "source"
    root.mkdir()

    (root / "small.txt").write_bytes(b"hello world\n")
    (root / "empty.bin").write_bytes(b"")

    sub = root / "docs"
    sub.mkdir()
    (sub / "notes.md").write_bytes(b"# notes\n\nsome content\n" * 4)

    # A file above the multithread cutoff.
    (root / "big.bin").write_bytes(b"\xa5" * LARGE_FILE_BYTES)

    # NFD-decomposed name: "café.txt" stored decomposed (e + combining acute).
    nfd_name = unicodedata.normalize("NFD", "café.txt")
    (root / nfd_name).write_bytes(b"accented name\n")

    # A valid symlink pointing at an in-tree file.
    (root / "link_to_small.txt").symlink_to(root / "small.txt")

    # A broken symlink (target does not exist).
    (root / "broken.link").symlink_to(root / "does-not-exist.dat")

    return root


@pytest.fixture
def fake_platform():
    """A deterministic, duck-typed Platform for tests.

    Returns identity including ``free_bytes`` (FR-D1/B2), SMART tri-state
    ``unavailable`` (never mapped to healthy, D-11/G-13), and a fixed birthtime.
    Duck-typed on purpose: it satisfies the same attribute/method shape the real
    macOS adapter exposes without importing ``platform.base``.
    """

    def _identity(mount: str):
        return types.SimpleNamespace(
            uuid="FAKE-UUID-0000-0000",
            hw_serial="FAKESERIAL123",
            fs_type="apfs",
            capacity_bytes=64 * 1024 * 1024 * 1024,
            free_bytes=32 * 1024 * 1024 * 1024,
            label="TEST-USB",
            media_kind="flash",
        )

    def _smart(device: str):
        return types.SimpleNamespace(status="unavailable", device_type=None)

    def _readonly(vol: str):
        return types.SimpleNamespace(
            mechanism="none", scope="advisory", enforced_by="code-only"
        )

    def _birthtime(path: str):
        return "2020-01-01T00:00:00Z"

    return types.SimpleNamespace(
        volume_identity=_identity,
        query_smart=_smart,
        # Device-node resolution defaults to identity (mount passed through), the
        # same graceful-degrade default the base Platform uses (FR-D5); attach now
        # calls this before query_smart, so the fake must expose it.
        resolve_device_node=lambda mount: mount,
        mount_source_readonly=_readonly,
        read_birthtime=_birthtime,
        # Sleep-inhibit is a no-op in tests (NFR-9 caffeinate is macOS-adapter only).
        inhibit_sleep=lambda: contextlib.nullcontext(),
    )


@pytest.fixture
def tmp_catalog(tmp_path: Path):
    """A file-backed WAL catalog under ``tmp_path`` with the M0 schema applied.

    Yields a live read/write ``sqlite3.Connection``. Imports the catalog module
    lazily so this fixture can be defined before that module exists.
    """
    from diskarchiver.catalog import db, migrations

    catalog_path = tmp_path / "catalog.sqlite"
    conn = db.connect(os.fspath(catalog_path))
    migrations.apply(conn)
    try:
        yield conn
    finally:
        conn.close()
