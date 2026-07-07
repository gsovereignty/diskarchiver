"""FR-C8 run estimator + hard caps + the ``estimate`` command (03-06 Task 1).

The estimator turns the NFR-7 ~2-week ceiling into a number: it projects the
Tier-2 object remainder → a char-heuristic token estimate → wall-clock at the
provider's probed ``tokens_per_sec`` (× a retry-overhead factor), compares it
against the NFR-7 ceiling, and REFUSES a run that breaches the configured hard
caps (``max_objects`` / ``max_hours``) rather than silently proceeding.

Pure-math tests drive a stub :class:`Capabilities` (fixed ``tokens_per_sec``) —
no real model is needed for the estimator arithmetic. The command test builds a
throwaway ``m1_catalog`` + config and feeds a measured ``tokens_per_sec`` so it
projects against real catalog counts without a live provider.
"""

from __future__ import annotations

import json
import os

import click
import pytest
from click.testing import CliRunner

from diskarchiver.cli import main
from diskarchiver.commands import estimate as estimate_cmd
from diskarchiver.llm import estimate as est
from diskarchiver.llm.protocol import Capabilities


def _items(n: int) -> list[dict]:
    """``n`` identical placement items (so token cost is exactly linear in ``n``)."""
    return [
        {
            "id": f"o{i}",
            "stage": "placement",
            "directories": ["some/dir"],
            "size": 1000,
            "mime": None,
            "exif": None,
        }
        for i in range(n)
    ]


# ── estimator arithmetic (stub Capabilities, no real model) ────────────────────


def test_wall_clock_doubles_when_object_count_doubles() -> None:
    caps = est.RunCaps(retry_overhead_factor=1.0)
    cap = Capabilities(tokens_per_sec=100.0, max_context=8192)

    r1 = est.estimate_from_items(_items(4), cap, caps)
    r2 = est.estimate_from_items(_items(8), cap, caps)

    assert r2["projected_wall_clock_hours"] == pytest.approx(
        2 * r1["projected_wall_clock_hours"]
    )


def test_wall_clock_halves_when_tokens_per_sec_doubles() -> None:
    caps = est.RunCaps(retry_overhead_factor=1.0)
    slow = Capabilities(tokens_per_sec=100.0, max_context=8192)
    fast = Capabilities(tokens_per_sec=200.0, max_context=8192)

    r_slow = est.estimate_from_items(_items(4), slow, caps)
    r_fast = est.estimate_from_items(_items(4), fast, caps)

    assert r_fast["projected_wall_clock_hours"] == pytest.approx(
        0.5 * r_slow["projected_wall_clock_hours"]
    )


def test_retry_overhead_factor_scales_projection() -> None:
    cap = Capabilities(tokens_per_sec=100.0, max_context=8192)
    base = est.estimate_from_items(_items(4), cap, est.RunCaps(retry_overhead_factor=1.0))
    heavy = est.estimate_from_items(_items(4), cap, est.RunCaps(retry_overhead_factor=2.0))

    assert heavy["projected_wall_clock_hours"] == pytest.approx(
        2 * base["projected_wall_clock_hours"]
    )
    assert heavy["retry_overhead_factor"] == 2.0


def test_run_over_max_objects_is_refused_and_enforce_raises() -> None:
    cap = Capabilities(tokens_per_sec=100.0, max_context=8192)
    caps = est.RunCaps(max_objects=2, max_hours=1e9, retry_overhead_factor=1.0)

    result = est.estimate_from_items(_items(5), cap, caps)

    assert result["refused"] is True
    assert result["object_count"] == 5
    with pytest.raises(est.CapExceeded):
        est.enforce_caps(result)


def test_run_over_max_hours_is_refused() -> None:
    cap = Capabilities(tokens_per_sec=100.0, max_context=8192)
    caps = est.RunCaps(max_objects=10**9, max_hours=1e-12, retry_overhead_factor=1.0)

    result = est.estimate_from_items(_items(5), cap, caps)

    assert result["refused"] is True
    with pytest.raises(est.CapExceeded):
        est.enforce_caps(result)


def test_within_nfr7_true_for_small_run_false_for_huge_run() -> None:
    caps = est.RunCaps(max_objects=10**12, max_hours=1e12, retry_overhead_factor=1.0)

    small = est.estimate_from_items(
        _items(4), Capabilities(tokens_per_sec=100.0, max_context=8192), caps
    )
    assert small["within_nfr7"] is True
    assert small["projected_wall_clock_hours"] < est.NFR7_CEILING_HOURS

    huge = est.estimate_from_items(
        _items(100_000), Capabilities(tokens_per_sec=0.001, max_context=8192), caps
    )
    assert huge["within_nfr7"] is False


def test_unprobed_throughput_cannot_be_validated_and_is_refused() -> None:
    # tokens_per_sec None (un-probed) ⇒ no projection possible ⇒ never silently proceed.
    cap = Capabilities(tokens_per_sec=None, max_context=8192)
    result = est.estimate_from_items(_items(3), cap, est.RunCaps())

    assert result["projected_wall_clock_hours"] is None
    assert result["within_nfr7"] is False
    assert result["refused"] is True
    with pytest.raises(est.CapExceeded):
        est.enforce_caps(result)


# ── estimate command (catalog-backed) ─────────────────────────────────────────


@pytest.fixture
def catalog_config(tmp_path):
    """Build an M1 catalog + a config file pointing at it; return the config path."""
    from fixtures.catalog_m1 import build_m1_catalog

    catalog_path = tmp_path / "m1.sqlite"
    conn = build_m1_catalog(os.fspath(catalog_path))
    conn.close()
    config_path = tmp_path / "diskarchiver.toml"
    config_path.write_text(
        f'catalog_path = "{catalog_path.as_posix()}"\n', encoding="utf-8"
    )
    return os.fspath(config_path)


def test_estimate_json_has_projection_and_nfr7_flag(catalog_config) -> None:
    out = estimate_cmd.run(catalog_config, tokens_per_sec=100.0, json_output=True)
    assert len(out) == 1
    payload = json.loads(out[0])
    assert "projected_wall_clock_hours" in payload
    assert "within_nfr7" in payload
    assert payload["object_count"] >= 0
    assert payload["tokens_per_sec"] == 100.0


def test_estimate_table_reports_the_projection(catalog_config) -> None:
    out = estimate_cmd.run(catalog_config, tokens_per_sec=100.0, json_output=False)
    joined = "\n".join(out).lower()
    assert "nfr-7" in joined or "nfr7" in joined
    assert "wall-clock" in joined


def test_estimate_refuses_oversized_run_as_clickexception(tmp_path) -> None:
    from fixtures.catalog_m1 import build_m1_catalog

    catalog_path = tmp_path / "m1.sqlite"
    build_m1_catalog(os.fspath(catalog_path)).close()
    config_path = tmp_path / "diskarchiver.toml"
    # A max_objects cap of 0 forces refusal on any non-empty remainder.
    config_path.write_text(
        f'catalog_path = "{catalog_path.as_posix()}"\n\n'
        "[classify]\nmax_objects = 0\n",
        encoding="utf-8",
    )
    with pytest.raises(click.ClickException):
        estimate_cmd.run(os.fspath(config_path), tokens_per_sec=100.0)


def test_cli_estimate_help_exits_zero() -> None:
    result = CliRunner().invoke(main, ["estimate", "--help"])
    assert result.exit_code == 0
