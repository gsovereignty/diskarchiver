"""Smoke test for the Phase-2 (M1) shared fixture harness (02-03).

UNMARKED on purpose: it runs in the default
``-m "not slow and not hardware and not benchmark"`` selection and is the
sampling anchor that proves the harness itself is sound before any plan builds
on it. It asserts:

* the multi-drive corpus has real cross-drive duplicates and a G-11 buried dir;
* the scale generator is correct at small N with a >1 duplicate factor, and the
  sensitive skeleton is labelled + force-keep;
* every fixture writes only under the pytest tmp root (threat guard T-02.3-01);
* the expensive 10M scale path is opt-in behind the ``benchmark`` marker
  (static guard, threat T-02.3-02);
* the mocked preflight platform reports the D2-20 fatal set + degrade knobs.
"""

from __future__ import annotations

import ast
import pathlib

import fixtures.scale as scale_mod
from fixtures.scale import generate_scale_catalog
from fixtures.sensitive_corpus import DECOY_RELPATHS, build_sensitive_corpus

_CROSS_DRIVE_SQL = (
    "SELECT hash FROM files GROUP BY hash HAVING COUNT(DISTINCT drive_id) > 1"
)


def test_multi_drive_has_cross_drive_dupes(multi_drive_catalog, tmp_catalog):
    cat = multi_drive_catalog
    assert len(cat.drives) >= 3

    sql_cross = {row[0] for row in tmp_catalog.execute(_CROSS_DRIVE_SQL).fetchall()}
    assert len(sql_cross) >= 1
    # The descriptor must match the catalog's own dedup result exactly.
    assert cat.cross_drive_dupe_hashes == sql_cross

    # objects count == distinct non-null files hashes.
    (n_objects,) = tmp_catalog.execute("SELECT COUNT(*) FROM objects").fetchone()
    (n_distinct,) = tmp_catalog.execute(
        "SELECT COUNT(DISTINCT hash) FROM files WHERE hash IS NOT NULL"
    ).fetchone()
    assert n_objects == n_distinct

    # The G-11 buried user dir is a real, non-empty on-disk directory.
    drive = cat.drives[0]
    buried = drive.source_root / drive.buried_user_dir
    assert buried.is_dir()
    assert any(buried.iterdir())


def test_scale_small_and_sensitive_labels(tmp_catalog, tmp_path):
    generate_scale_catalog(tmp_catalog, n_files=10_000, n_unique=4_000)

    (n_files,) = tmp_catalog.execute("SELECT COUNT(*) FROM files").fetchone()
    (n_objects,) = tmp_catalog.execute("SELECT COUNT(*) FROM objects").fetchone()
    assert n_files == 10_000
    assert n_objects == 4_000
    assert n_files / n_objects > 1  # a controlled duplicate factor

    items = build_sensitive_corpus(tmp_path)
    assert items  # non-empty skeleton
    for item in items:
        assert item.expected_force_keep is True
        assert item.expected_placement == "sensitive/"
        assert (tmp_path / item.relpath).is_file()


def test_fixtures_write_only_under_tmp(multi_drive_catalog, cas_dest, tmp_path):
    tmp_root = str(tmp_path.resolve())
    # Every generated drive source tree stays under the tmp sandbox.
    for drive in multi_drive_catalog.drives:
        assert str(drive.source_root.resolve()).startswith(tmp_root)
    # The CAS destination and its subdirs stay under the tmp sandbox.
    assert str(cas_dest.resolve()).startswith(tmp_root)
    for sub in ("staging", "INGEST", "archive"):
        assert (cas_dest / sub).is_dir()
        assert str((cas_dest / sub).resolve()).startswith(tmp_root)


def test_scale_generator_not_invoked_on_default_run():
    """Static guard: the full-scale literal never appears in executable code.

    Strips the module docstring (via ast) and ``#`` comment lines, then asserts
    the 10M/4M literals appear in neither — the expensive path is reachable only
    from a benchmark-marked caller that passes the numbers in explicitly.
    """
    src = pathlib.Path(scale_mod.__file__).read_text(encoding="utf-8")
    tree = ast.parse(src)
    doc = ast.get_docstring(tree, clean=False)

    lines = src.splitlines()
    # Blank out the module docstring span so guidance prose is not scanned.
    if doc is not None:
        body0 = tree.body[0]
        expr = getattr(body0, "value", None)
        if isinstance(expr, ast.Constant) and isinstance(expr.value, str):
            for ln in range(body0.lineno - 1, body0.end_lineno):
                lines[ln] = ""
    # Drop whole-line comments.
    executable = "\n".join(ln for ln in lines if not ln.lstrip().startswith("#"))

    assert "10_000_000" not in executable
    assert "4_000_000" not in executable
    # The decoys constant is exported for negative-control reuse (import sanity).
    assert DECOY_RELPATHS


def test_mock_preflight_capabilities(mock_preflight_platform):
    # Defaults: fatal-capable (D2-20), nothing degraded.
    report = mock_preflight_platform().probe_destination("/dest")
    assert report.fatal_capable is True
    assert report.cross_dir_atomic_rename is True
    assert report.degraded == []

    # Forced EXDEV → cross-dir atomic rename fails → fatal block (FR-I8).
    exdev = mock_preflight_platform(force_exdev=True).probe_destination("/dest")
    assert exdev.cross_dir_atomic_rename is False
    assert exdev.fatal_capable is False

    # Forced degrade → still fatal-capable, but degrade signals are present.
    degraded = mock_preflight_platform(force_degrade=True).probe_destination("/dest")
    assert degraded.fatal_capable is True
    assert degraded.degraded
