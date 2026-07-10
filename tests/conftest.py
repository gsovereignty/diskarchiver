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

    def _list_volumes():
        # Two distinct duck-typed candidates (different mount + label), each with a
        # nested identity of the same shape ``_identity`` produces. Enumeration is
        # READ-ONLY in the real adapter (NFR-1); the fake just returns a fixed set.
        return [
            types.SimpleNamespace(
                mount="/Volumes/TEST-USB",
                identity=types.SimpleNamespace(
                    uuid="FAKE-UUID-0000-0000",
                    hw_serial="FAKESERIAL123",
                    fs_type="apfs",
                    capacity_bytes=64 * 1024 * 1024 * 1024,
                    free_bytes=32 * 1024 * 1024 * 1024,
                    label="TEST-USB",
                    media_kind="flash",
                ),
            ),
            types.SimpleNamespace(
                mount="/Volumes/PHOTOS-WD",
                identity=types.SimpleNamespace(
                    uuid="FAKE-UUID-1111-1111",
                    hw_serial="FAKESERIAL999",
                    fs_type="exfat",
                    capacity_bytes=128 * 1024 * 1024 * 1024,
                    free_bytes=64 * 1024 * 1024 * 1024,
                    label="PHOTOS-WD",
                    media_kind="rotational",
                ),
            ),
        ]

    return types.SimpleNamespace(
        volume_identity=_identity,
        # READ-ONLY enumeration of mounted candidate volumes (FR-D2 picker); the
        # register verb calls this when no explicit path is supplied.
        list_volumes=_list_volumes,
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


# ── Phase 2 (M1) integration-test fixtures ────────────────────────────────────
# Additive to the M0 fixtures above; they wire the shared corpora + destination
# harness every selection/CAS/dedup/ingest plan consumes. All writes stay
# strictly under pytest tmp directories (threat register T-02.3-01).


@pytest.fixture
def cas_dest(tmp_path: Path) -> Path:
    """A single-filesystem CAS/ingest destination root under ``tmp_path``.

    Creates ``dest/`` with ``staging/``, ``INGEST/``, and ``archive/`` subdirs
    on one filesystem by construction (they share ``tmp_path``), so
    materialization is an atomic rename, never a second copy (DD-3 / FR-I8).
    This is the CAS/ingest target for the 02-08/09/13 integration tests.
    """
    dest = tmp_path / "dest"
    for sub in ("staging", "INGEST", "archive"):
        (dest / sub).mkdir(parents=True, exist_ok=True)
    return dest


@pytest.fixture
def mock_preflight_platform():
    """Factory yielding a duck-typed Platform whose destination capability probe
    returns a controllable verdict set, so ``preflight-dest`` tests (02-13) need
    no real volume.

    The returned object exposes ``probe_destination(dest)`` → a report namespace
    carrying the D2-20 FATAL capability set (cross-directory atomic rename / no
    EXDEV, basic create/rename/delete, free-space reporting) plus the degrade
    signals (birthtime settability, case-sensitivity, mtime granularity,
    path-length). ``report.fatal_capable`` is the hard-block verdict;
    ``report.degraded`` lists the warn-and-degrade capabilities.

    Knobs (parametrizable, per the "factory not fixed object" contract):
      * ``force_exdev=True`` — cross-dir atomic rename fails ⇒ ``fatal_capable``
        is ``False`` (the FR-I8 hard block).
      * ``force_degrade=True`` — the degrade capabilities regress; ``fatal_capable``
        stays ``True`` but ``degraded`` is non-empty (warn-and-continue).
    """

    def make(*, force_exdev: bool = False, force_degrade: bool = False):
        degraded: list[str] = []
        if force_degrade:
            degraded = ["birthtime", "case-sensitivity", "mtime-granularity", "path-length"]

        report = types.SimpleNamespace(
            cross_dir_atomic_rename=not force_exdev,
            create_rename_delete=True,
            free_bytes=512 * 1024 * 1024 * 1024,
            birthtime_settable=not force_degrade,
            case_sensitive=force_degrade,  # APFS default is case-INSENSITIVE (D2-19)
            mtime_granularity_s=1.0 if force_degrade else 0.001,
            max_path_length=255 if force_degrade else 1024,
            degraded=degraded,
        )
        report.fatal_capable = (
            report.cross_dir_atomic_rename
            and report.create_rename_delete
            and report.free_bytes is not None
        )

        def probe_destination(dest):  # noqa: ARG001 — verdict is knob-driven, not path-driven
            return report

        return types.SimpleNamespace(probe_destination=probe_destination)

    return make


@pytest.fixture
def m1_catalog(tmp_path: Path):
    """Yield a freshly built, deterministic synthetic M1 catalog (Phase 3 / M2).

    Wraps ``fixtures.catalog_m1.build_m1_catalog`` — a fully-migrated catalog
    populated with the M1-shape corpus (objects/files/tree_instances/selection
    classifications) including the two D3-04 force-override populations (a
    ``sensitive`` object and a ``backup:time-machine`` tree with a member). The
    factory is imported lazily (mirrors ``tmp_catalog``/``multi_drive_catalog``)
    so merely defining this fixture never affects collection. Closes the
    connection on teardown.
    """
    from fixtures.catalog_m1 import build_m1_catalog

    conn = build_m1_catalog(os.fspath(tmp_path / "m1_catalog.sqlite"))
    try:
        yield conn
    finally:
        conn.close()


@pytest.fixture
def multi_drive_catalog(tmp_catalog, tmp_path: Path):
    """Build and yield the synthetic multi-drive corpus over ``tmp_catalog``.

    ``tmp_catalog`` already has migration 002 (objects/tree_instances/…) applied,
    so the generator can populate ``objects`` from the ``files`` hashes. Imports
    the generator lazily (mirrors ``tmp_catalog``) so merely defining this
    fixture never affects collection.
    """
    from fixtures.multi_drive import generate_multi_drive

    return generate_multi_drive(tmp_catalog, tmp_path)
