"""``export`` verb — FR-Q5 catalog subset export to JSON / CSV (+ optional parquet).

Presentation-only, read-only. Like :mod:`diskarchiver.commands.dupes` it opens a
read-only WAL connection (:func:`db.connect_readonly` — never blocks the single
writer, T-3-05) and issues one parameterized ``SELECT``. The result set is serialized
with zero-dependency stdlib codecs — a JSON array or a CSV header+rows — with BLOB
columns hex-encoded via the ``reports.py`` ``_hexit`` idiom so the output is JSON-safe
and human-readable. Written to ``out`` when given, else returned as output lines.

The verb doubles as the external inspection surface for pilot classifications
(D3-09): ``export --stage placement --format csv --out pilot.csv`` produces a file
openable in a spreadsheet. Full HTML review packs are FR-P2/M3, not here.

Two subsets:

  * ``classifications`` (default) — ``classifications`` joined to ``objects``, the
    per-verdict audit rows; filterable by ``stage`` / ``tier`` / ``status`` (all
    bound parameters, never interpolated — ASVS V5 / T-3-05).
  * ``objects`` — the unique-content table; no stage/tier/status columns, so those
    filters are a clean user error against it.

An unknown subset, an unknown format, or a filter that does not apply to the chosen
subset raises :class:`click.ClickException` — a clean non-zero exit, never a traceback.

The optional ``parquet`` format lives behind a lazy import of ``pyarrow`` (an OPTIONAL
dependency, not part of the zero-dependency core). When ``pyarrow`` is absent the
format is a clean actionable ``ClickException``, never a raw ``ImportError``.
"""

from __future__ import annotations

import csv
import io
import json
import sqlite3

import click

from ..catalog import db
from . import open_catalog

#: Codecs this verb can serialize to. ``parquet`` is gated by an optional dependency.
_FORMATS = ("json", "csv", "parquet")


def _hexit(value: object) -> object:
    """Hex-encode a BLOB for JSON/CSV-safe, human-readable output (reports.py idiom)."""
    if isinstance(value, (bytes, bytearray)):
        return value.hex()
    return value


# ── subset definitions ────────────────────────────────────────────────────────
# Each subset is a base SELECT, the filter columns it accepts (CLI flag → bound
# column expression), and a stable ORDER BY so the export is reproducible.
_SUBSETS: dict[str, dict] = {
    "classifications": {
        "sql": (
            "SELECT c.hash, o.size, o.sensitive, c.stage, c.tier, c.source, "
            "c.category, c.dest_suggestion, c.confidence, c.rationale, "
            "c.input_digest, c.status, c.created_at "
            "FROM classifications c JOIN objects o ON o.hash = c.hash"
        ),
        "filters": {"stage": "c.stage", "tier": "c.tier", "status": "c.status"},
        "order": " ORDER BY c.hash, c.stage, c.tier, c.source",
    },
    "objects": {
        "sql": "SELECT hash, size, state, staged_at, archived_at, sensitive, thumb FROM objects",
        "filters": {},
        "order": " ORDER BY hash",
    },
}


def _stored_stage_token(stage: str | None) -> str | None:
    """Map a user-supplied ``--stage`` filter to the stored column token (D-k2o-1).

    The stage-1 concept was renamed to "selection", but the persisted
    ``classifications.stage`` token remains the byte string ``'disposition'`` (a
    token migration is deferred). So the CLI accepts BOTH the new name
    ``selection`` and the legacy ``'disposition'`` for back-compat and queries the
    stored token either way. Other values (e.g. ``placement``) pass through.
    """
    if stage == "selection":
        return "disposition"
    return stage


def _build_query(
    subset: str, stage: str | None, tier: str | None, status: str | None
) -> tuple[str, list[object]]:
    """Compose the parameterized SELECT for ``subset`` with any applicable filters.

    Filters are bound parameters, never string-interpolated (T-3-05). A filter that
    is not valid for the chosen subset is a clean user error.
    """
    spec = _SUBSETS[subset]
    requested = {"stage": _stored_stage_token(stage), "tier": tier, "status": status}
    clauses: list[str] = []
    params: list[object] = []
    for name, value in requested.items():
        if value is None:
            continue
        column = spec["filters"].get(name)
        if column is None:
            raise click.ClickException(
                f"filter '--{name}' is only valid for the "
                f"'classifications' subset, not '{subset}'."
            )
        clauses.append(f"{column} = ?")
        params.append(value)
    sql = spec["sql"]
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += spec["order"]
    return sql, params


def _fetch(
    catalog_path: str, subset: str, stage: str | None, tier: str | None, status: str | None
) -> tuple[list[str], list[dict]]:
    """Run the subset query over a read-only connection; return (columns, rows).

    Every BLOB value is hex-encoded via :func:`_hexit` so the rows are JSON/CSV-safe.
    """
    sql, params = _build_query(subset, stage, tier, status)
    conn: sqlite3.Connection = db.connect_readonly(catalog_path)
    try:
        cur = conn.execute(sql, params)
        columns = [d[0] for d in cur.description]
        rows = [
            {col: _hexit(val) for col, val in zip(columns, record, strict=True)}
            for record in cur.fetchall()
        ]
    finally:
        conn.close()
    return columns, rows


# ── serializers ───────────────────────────────────────────────────────────────


def _to_json(rows: list[dict]) -> str:
    return json.dumps(rows)


def _to_csv(columns: list[str], rows: list[dict]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=columns)
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    return buf.getvalue()


def _write_parquet(columns: list[str], rows: list[dict], out: str) -> None:
    """Write ``rows`` to a parquet file — behind a lazy, optional ``pyarrow`` import.

    ``pyarrow`` is an OPTIONAL dependency, deliberately NOT in the zero-dependency
    core (its legitimacy verification + install is a deferred blocking-human step,
    see deferred-items.md). A missing package is a clean, actionable user error here,
    never a raw ``ImportError`` traceback and never a silent fallback.
    """
    try:
        import pyarrow as pa  # noqa: PLC0415 — lazy so the core stays zero-dep
        import pyarrow.parquet as pq  # noqa: PLC0415
    except ImportError as exc:
        raise click.ClickException(
            "parquet output requires the optional 'pyarrow' package, which is not "
            "installed. Install and verify pyarrow first (deferred — see "
            "deferred-items.md), or use --format json/csv for a zero-dependency export."
        ) from exc

    table = pa.table({col: [row.get(col) for row in rows] for col in columns})
    pq.write_table(table, out)


# ── entrypoint ────────────────────────────────────────────────────────────────


def run(
    config_path: str | None,
    subset: str = "classifications",
    fmt: str = "json",
    out: str | None = None,
    stage: str | None = None,
    tier: str | None = None,
    status: str | None = None,
) -> list[str]:
    """Export a catalog subset to JSON/CSV/parquet (FR-Q5).

    Returns the serialized output as lines (echoed by the CLI) when ``out`` is None,
    else writes the file and returns a one-line confirmation. Read-only throughout.
    """
    if subset not in _SUBSETS:
        raise click.ClickException(
            f"unknown subset '{subset}' — choose one of: {', '.join(sorted(_SUBSETS))}."
        )
    if fmt not in _FORMATS:
        raise click.ClickException(
            f"unknown format '{fmt}' — choose one of: {', '.join(_FORMATS)}."
        )

    # Ensure the catalog exists / is migrated (RW), then read through a read-only WAL
    # connection so the export can never mutate the catalog or block the writer.
    cfg, rw = open_catalog(config_path)
    rw.close()

    columns, rows = _fetch(cfg.catalog_path, subset, stage, tier, status)

    if fmt == "parquet":
        if out is None:
            raise click.ClickException(
                "parquet is a binary format — pass --out <path> to write the file."
            )
        _write_parquet(columns, rows, out)
        return [f"wrote {len(rows)} {subset} row(s) to {out} (parquet)"]

    if fmt == "json":
        payload = _to_json(rows)
        if out is not None:
            with open(out, "w", encoding="utf-8") as fh:  # nfr1-dest-write: user --out
                fh.write(payload)
            return [f"wrote {len(rows)} {subset} row(s) to {out} (json)"]
        return [payload]

    # fmt == "csv"
    payload = _to_csv(columns, rows)
    if out is not None:
        with open(out, "w", encoding="utf-8", newline="") as fh:  # nfr1-dest-write: user --out
            fh.write(payload)
        return [f"wrote {len(rows)} {subset} row(s) to {out} (csv)"]
    # Return one line per CSV record (header + rows), trailing newline stripped.
    return payload.splitlines()
