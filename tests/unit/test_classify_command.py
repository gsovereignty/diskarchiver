"""Behaviour tests for the ``classify`` verb (03-03): Tier-1 run + coverage/fit report.

Fixture-backed: each test builds a deterministic ``m1_catalog`` at a tmp path and
points a throwaway ``diskarchiver.toml`` at it, then drives ``commands.classify.run``
directly (the CLI layer is a thin ``_echo(impl.run(...))`` wrapper).
"""

from __future__ import annotations

import json
import os

import blake3
import click
import pytest

from diskarchiver.commands import classify


def _digest(label: str) -> bytes:
    return blake3.blake3(label.encode("utf-8")).digest()


@pytest.fixture
def catalog_config(tmp_path):
    """Build an M1 catalog + a config file pointing at it; return (config_path, catalog_path)."""
    from fixtures.catalog_m1 import build_m1_catalog

    catalog_path = tmp_path / "m1.sqlite"
    conn = build_m1_catalog(os.fspath(catalog_path))
    conn.close()
    config_path = tmp_path / "diskarchiver.toml"
    config_path.write_text(f'catalog_path = "{catalog_path.as_posix()}"\n', encoding="utf-8")
    return os.fspath(config_path), os.fspath(catalog_path)


def _placement_rows(catalog_path: str) -> int:
    from diskarchiver.catalog import db

    conn = db.connect_readonly(catalog_path)
    try:
        (n,) = conn.execute(
            "SELECT COUNT(*) FROM classifications WHERE stage='placement' AND tier='rule'"
        ).fetchone()
    finally:
        conn.close()
    return int(n)


# ── --tier1 ───────────────────────────────────────────────────────────────────


def test_tier1_writes_placement_rows_and_reports(catalog_config) -> None:
    config_path, catalog_path = catalog_config
    lines = classify.run(config_path, slug="m1-drive-01", tier1=True)
    assert len(lines) == 1
    summary = lines[0]
    assert "placed" in summary.lower()
    assert "Tier-2 remainder" in summary
    # The engine wrote the 7 Tier-1 placement rows over the fixture.
    assert _placement_rows(catalog_path) == 7


def test_tier1_is_idempotent_on_rerun(catalog_config) -> None:
    config_path, catalog_path = catalog_config
    classify.run(config_path, slug="m1-drive-01", tier1=True)
    classify.run(config_path, slug="m1-drive-01", tier1=True)
    assert _placement_rows(catalog_path) == 7  # DELETE-then-UPSERT: no accretion


def test_tier1_requires_a_slug(catalog_config) -> None:
    config_path, _ = catalog_config
    with pytest.raises(click.ClickException):
        classify.run(config_path, tier1=True)


def test_unknown_slug_raises_clickexception_not_traceback(catalog_config) -> None:
    config_path, _ = catalog_config
    with pytest.raises(click.ClickException):
        classify.run(config_path, slug="no-such-drive", tier1=True)


def test_no_mode_is_a_clean_user_error(catalog_config) -> None:
    config_path, _ = catalog_config
    with pytest.raises(click.ClickException):
        classify.run(config_path)


# ── --coverage ──────────────────────────────────────────────────────────────


def test_coverage_json_has_coverage_pct_and_per_bucket(catalog_config) -> None:
    config_path, _ = catalog_config
    classify.run(config_path, slug="m1-drive-01", tier1=True)  # place first
    out = classify.run(config_path, coverage=True, json_output=True)
    assert len(out) == 1
    payload = json.loads(out[0])
    assert "coverage_pct" in payload
    assert "per_bucket" in payload
    assert payload["coverage_pct"] == pytest.approx(2 / 4 * 100.0)
    buckets = {b["bucket"] for b in payload["per_bucket"]}
    assert {"memories", "documents", "correspondence", "library"} <= buckets


def test_coverage_table_renders_the_80pct_bar(catalog_config) -> None:
    config_path, _ = catalog_config
    classify.run(config_path, slug="m1-drive-01", tier1=True)
    out = classify.run(config_path, coverage=True, json_output=False)
    joined = "\n".join(out)
    assert "coverage" in joined.lower()
    assert "80%" in joined
    assert "Taxonomy fit" in joined


def test_coverage_before_placement_reports_zero(catalog_config) -> None:
    config_path, _ = catalog_config
    out = classify.run(config_path, coverage=True, json_output=True)
    payload = json.loads(out[0])
    assert payload["placed"] == 0
    assert payload["coverage_pct"] == 0.0
