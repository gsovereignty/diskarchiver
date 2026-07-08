"""Behaviour tests for the ``export`` verb (03-09): FR-Q5 catalog subset export.

Fixture-backed like ``test_classify_command``: each test builds a deterministic
``m1_catalog`` at a tmp path, points a throwaway ``diskarchiver.toml`` at it, runs
the Tier-1 placement engine to populate ``stage='placement' tier='rule'`` rows, and
seeds ONE ``tier='llm'`` placement row so the ``--tier llm`` narrowing has a hit.
The command is driven directly (the CLI layer is a thin ``_echo(impl.run(...))``).

Two output codecs are exercised: JSON (a single-line array) and CSV (header + rows),
both zero-dependency stdlib. The core assertion is *lossless round-trip*: reading the
exported file back reproduces the selected rows (hash hex-encoded, category, source,
confidence, status, input_digest). The optional ``parquet`` path (Task 3) lives behind
a lazy import — its absence must be a clean ``ClickException``, never a traceback.
"""

from __future__ import annotations

import csv
import importlib.util
import json
import os

import blake3
import click
import pytest

from diskarchiver.commands import classify, export

_HAS_PYARROW = importlib.util.find_spec("pyarrow") is not None

#: A fixed LLM placement row we seed so ``--tier llm`` narrows to exactly one row we
#: fully control (independent of whatever the Tier-1 engine emits).
_LLM_HASH_LABEL = "quarterly-report"
_LLM_CATEGORY = "documents/reports"
_LLM_SOURCE = "mock+place-v1"
_LLM_CONFIDENCE = 0.8125
_LLM_INPUT_DIGEST = "deadbeefcafef00d"
_TS = "2026-07-07T00:00:00Z"


def _digest(label: str) -> bytes:
    return blake3.blake3(label.encode("utf-8")).digest()


@pytest.fixture
def catalog_config(tmp_path):
    """Build an M1 catalog + a config pointing at it, place Tier-1, seed one LLM row.

    Returns ``(config_path, catalog_path)``. After setup the ``classifications``
    table holds: 5 fixture disposition rows + 7 Tier-1 placement rows + 1 seeded LLM
    placement row = 13 rows, of which 8 are ``stage='placement'`` and exactly 1 is
    ``tier='llm'``.
    """
    from fixtures.catalog_m1 import build_m1_catalog

    from diskarchiver.catalog import db, migrations

    catalog_path = tmp_path / "m1.sqlite"
    conn = build_m1_catalog(os.fspath(catalog_path))
    conn.close()

    config_path = tmp_path / "diskarchiver.toml"
    config_path.write_text(f'catalog_path = "{catalog_path.as_posix()}"\n', encoding="utf-8")

    # Populate the deterministic Tier-1 placement rows (7 over m1-drive-01).
    classify.run(os.fspath(config_path), slug="m1-drive-01", tier1=True)

    # Seed exactly one Tier-2 (llm) placement row for the narrowing/round-trip tests.
    conn = db.connect(os.fspath(catalog_path))
    migrations.apply(conn)
    conn.execute(
        "INSERT INTO classifications "
        "(hash, stage, tier, source, category, dest_suggestion, confidence, "
        " rationale, input_digest, status, created_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(hash, stage, tier, source) DO UPDATE SET category=excluded.category",
        (
            _digest(_LLM_HASH_LABEL),
            "placement",
            "llm",
            _LLM_SOURCE,
            _LLM_CATEGORY,
            _LLM_CATEGORY,
            _LLM_CONFIDENCE,
            "a model rationale scratchpad",
            _LLM_INPUT_DIGEST,
            "proposed",
            _TS,
        ),
    )
    conn.commit()
    conn.close()

    return os.fspath(config_path), os.fspath(catalog_path)


# ── JSON export + round-trip ──────────────────────────────────────────────────


def test_json_export_to_stdout_is_a_single_json_array(catalog_config) -> None:
    config_path, _ = catalog_config
    lines = export.run(config_path, fmt="json")
    assert len(lines) == 1  # one line = one JSON document
    rows = json.loads(lines[0])
    assert isinstance(rows, list)
    assert len(rows) == 13  # 5 disposition + 7 tier-1 placement + 1 llm placement


def test_json_export_hex_encodes_blob_hashes(catalog_config) -> None:
    config_path, _ = catalog_config
    rows = json.loads(export.run(config_path, fmt="json")[0])
    for row in rows:
        # BLOB hash is hex-encoded on output (JSON-safe, human-readable).
        assert isinstance(row["hash"], str)
        bytes.fromhex(row["hash"])  # valid hex, raises otherwise


def test_json_round_trip_reproduces_the_selected_llm_row(catalog_config) -> None:
    config_path, _ = catalog_config
    rows = json.loads(export.run(config_path, fmt="json", stage="placement", tier="llm")[0])
    assert len(rows) == 1
    row = rows[0]
    assert row["hash"] == _digest(_LLM_HASH_LABEL).hex()
    assert row["category"] == _LLM_CATEGORY
    assert row["source"] == _LLM_SOURCE
    assert row["confidence"] == _LLM_CONFIDENCE
    assert row["status"] == "proposed"
    assert row["input_digest"] == _LLM_INPUT_DIGEST


def test_json_export_to_file_writes_and_round_trips(catalog_config, tmp_path) -> None:
    config_path, _ = catalog_config
    out_file = tmp_path / "subset.json"
    summary = export.run(config_path, fmt="json", out=os.fspath(out_file))
    assert len(summary) == 1
    assert str(out_file) in summary[0]
    written = json.loads(out_file.read_text(encoding="utf-8"))
    assert len(written) == 13
    assert all(isinstance(r["hash"], str) for r in written)


# ── CSV export + round-trip ───────────────────────────────────────────────────


def test_csv_export_to_stdout_has_header_and_rows(catalog_config) -> None:
    config_path, _ = catalog_config
    lines = export.run(config_path, fmt="csv")
    assert len(lines) == 1 + 13  # header + one line per row
    reader = csv.DictReader(lines)
    parsed = list(reader)
    assert len(parsed) == 13
    assert "hash" in reader.fieldnames
    assert "category" in reader.fieldnames


def test_csv_export_to_file_round_trips_the_llm_row(catalog_config, tmp_path) -> None:
    config_path, _ = catalog_config
    out_file = tmp_path / "subset.csv"
    export.run(config_path, fmt="csv", out=os.fspath(out_file), stage="placement", tier="llm")
    with open(out_file, newline="", encoding="utf-8") as fh:
        parsed = list(csv.DictReader(fh))
    assert len(parsed) == 1
    row = parsed[0]
    assert row["hash"] == _digest(_LLM_HASH_LABEL).hex()
    assert row["category"] == _LLM_CATEGORY
    assert row["source"] == _LLM_SOURCE
    assert float(row["confidence"]) == _LLM_CONFIDENCE
    assert row["status"] == "proposed"
    assert row["input_digest"] == _LLM_INPUT_DIGEST


# ── filters narrow the subset ─────────────────────────────────────────────────


def test_stage_filter_narrows_to_placement(catalog_config) -> None:
    config_path, _ = catalog_config
    placement = json.loads(export.run(config_path, fmt="json", stage="placement")[0])
    disposition = json.loads(export.run(config_path, fmt="json", stage="disposition")[0])
    assert len(placement) == 8  # 7 tier-1 + 1 llm
    assert len(disposition) == 5
    assert all(r["stage"] == "placement" for r in placement)


def test_stage_and_tier_filter_narrows_to_the_single_llm_row(catalog_config) -> None:
    config_path, _ = catalog_config
    rows = json.loads(export.run(config_path, fmt="json", stage="placement", tier="llm")[0])
    assert len(rows) == 1
    assert rows[0]["tier"] == "llm"


def test_status_filter_narrows(catalog_config) -> None:
    config_path, _ = catalog_config
    proposed = json.loads(export.run(config_path, fmt="json", status="proposed")[0])
    approved = json.loads(export.run(config_path, fmt="json", status="approved")[0])
    # The fixture dispositions are 'approved'; Tier-1 placements + the llm row are 'proposed'.
    assert all(r["status"] == "proposed" for r in proposed)
    assert all(r["status"] == "approved" for r in approved)
    assert len(proposed) + len(approved) == 13


# ── objects subset ────────────────────────────────────────────────────────────


def test_objects_subset_exports_object_rows(catalog_config) -> None:
    config_path, _ = catalog_config
    rows = json.loads(export.run(config_path, subset="objects", fmt="json")[0])
    assert len(rows) == 14  # the fixture object corpus
    assert all(isinstance(r["hash"], str) for r in rows)
    assert "size" in rows[0]


def test_objects_subset_rejects_a_classification_only_filter(catalog_config) -> None:
    config_path, _ = catalog_config
    with pytest.raises(click.ClickException):
        export.run(config_path, subset="objects", fmt="json", stage="placement")


# ── clean user errors (never a traceback) ─────────────────────────────────────


def test_unknown_format_raises_clickexception(catalog_config) -> None:
    config_path, _ = catalog_config
    with pytest.raises(click.ClickException):
        export.run(config_path, fmt="xml")


def test_unknown_subset_raises_clickexception(catalog_config) -> None:
    config_path, _ = catalog_config
    with pytest.raises(click.ClickException):
        export.run(config_path, subset="bogus", fmt="json")


# ── parquet (optional-dependency path) ────────────────────────────────────────


@pytest.mark.skipif(
    _HAS_PYARROW, reason="pyarrow is installed — the clean-absence error cannot fire"
)
def test_parquet_without_pyarrow_is_a_clean_clickexception(catalog_config, tmp_path) -> None:
    """With pyarrow absent, parquet is a clean actionable error, never an ImportError."""
    config_path, _ = catalog_config
    out_file = tmp_path / "subset.parquet"
    with pytest.raises(click.ClickException) as exc:
        export.run(config_path, fmt="parquet", out=os.fspath(out_file))
    # Names the optional dependency and points at a zero-dep alternative — not a traceback.
    assert "pyarrow" in str(exc.value).lower()
    assert not out_file.exists()  # nothing written on the failed path


def test_parquet_requires_an_out_path(catalog_config) -> None:
    """parquet is binary — writing to stdout is a clean user error (independent of pyarrow)."""
    config_path, _ = catalog_config
    with pytest.raises(click.ClickException):
        export.run(config_path, fmt="parquet", out=None)


@pytest.mark.skipif(not _HAS_PYARROW, reason="pyarrow not installed (optional dep, deferred)")
def test_parquet_round_trips_the_selected_rows_when_pyarrow_present(
    catalog_config, tmp_path
) -> None:
    import pyarrow.parquet as pq  # noqa: PLC0415 — only reached when pyarrow is present

    config_path, _ = catalog_config
    out_file = tmp_path / "subset.parquet"
    export.run(config_path, fmt="parquet", out=os.fspath(out_file), stage="placement", tier="llm")
    table = pq.read_table(os.fspath(out_file))
    records = table.to_pylist()
    assert len(records) == 1
    row = records[0]
    assert row["hash"] == _digest(_LLM_HASH_LABEL).hex()
    assert row["category"] == _LLM_CATEGORY
    assert row["source"] == _LLM_SOURCE
    assert row["confidence"] == _LLM_CONFIDENCE
    assert row["status"] == "proposed"
    assert row["input_digest"] == _LLM_INPUT_DIGEST
