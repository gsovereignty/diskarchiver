"""FR-R2 audit-trail completeness: dual-write events row + JSONL line (T-07-01).

Drives every mutating command path via ``CliRunner`` — register (device/drive +
path), attach (binding + SMART), scan (open + complete) — and asserts that the
audit trail has NO gap: for each mutating op there is a matching ``events`` row
AND a matching JSONL line (same ``subject``/``kind``), the two counts are equal,
each op carries a stable ``kind`` + a JSON ``detail`` payload, and the scan
lifecycle emits both an ``open`` and a ``complete`` transition with ISO-8601 UTC
timestamps.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
from collections import Counter

from diskarchiver.cli import main

SLUG = "audit-usb"
_ISO_UTC = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def _install(monkeypatch, fake_platform):
    monkeypatch.setattr(
        "diskarchiver.platform.get_platform", lambda: fake_platform, raising=False
    )


def _run_full_lifecycle(cli_runner, tmp_path, synthetic_tree):
    catalog_path = tmp_path / "catalog.sqlite"
    config_path = tmp_path / "diskarchiver.toml"
    config_path.write_text(f'catalog_path = "{catalog_path}"\n')
    src = os.fspath(synthetic_tree)
    cfg = ["--config", os.fspath(config_path)]

    for args in (
        ["register", src, "black WD usb", "--slug", SLUG],
        ["attach", src, "--confirm", SLUG],
        ["scan", SLUG],
    ):
        r = cli_runner.invoke(main, [*cfg, *args])
        assert r.exit_code == 0, r.output

    jsonl_path = catalog_path.with_name(catalog_path.stem + ".events.jsonl")
    return catalog_path, jsonl_path


def _events_rows(catalog_path):
    conn = sqlite3.connect(os.fspath(catalog_path))
    try:
        return conn.execute("SELECT at, actor, kind, subject, detail FROM events").fetchall()
    finally:
        conn.close()


def _jsonl_lines(jsonl_path):
    return [json.loads(line) for line in jsonl_path.read_text(encoding="utf-8").splitlines()]


def test_dual_write_has_no_gap_equal_counts(
    cli_runner, tmp_path, synthetic_tree, fake_platform, monkeypatch
):
    _install(monkeypatch, fake_platform)
    catalog_path, jsonl_path = _run_full_lifecycle(cli_runner, tmp_path, synthetic_tree)

    rows = _events_rows(catalog_path)
    lines = _jsonl_lines(jsonl_path)

    # Completeness: exactly one JSONL line per events row — no audit-trail gap.
    assert len(rows) == len(lines), (len(rows), len(lines))

    row_keys = Counter((kind, subject) for _at, _actor, kind, subject, _detail in rows)
    line_keys = Counter((ln["kind"], ln["subject"]) for ln in lines)
    assert row_keys == line_keys


def test_each_mutating_op_has_stable_kind_and_detail(
    cli_runner, tmp_path, synthetic_tree, fake_platform, monkeypatch
):
    _install(monkeypatch, fake_platform)
    catalog_path, jsonl_path = _run_full_lifecycle(cli_runner, tmp_path, synthetic_tree)

    rows = _events_rows(catalog_path)
    kinds = {kind for _at, _actor, kind, _subject, _detail in rows}
    # Each mutating command path contributes its own stable kind.
    assert {"register", "register-path", "attach", "scan-open", "scan"} <= kinds

    for at, _actor, _kind, _subject, detail in rows:
        assert _ISO_UTC.match(at), at  # FR-R4 ISO-8601 UTC timestamps
        assert detail is not None  # every op carries a JSON detail payload
        json.loads(detail)  # valid JSON

    # And the JSONL half mirrors both timestamp + detail.
    for ln in _jsonl_lines(jsonl_path):
        assert _ISO_UTC.match(ln["at"]), ln
        assert ln["detail"] is not None


def test_scan_lifecycle_emits_open_and_complete(
    cli_runner, tmp_path, synthetic_tree, fake_platform, monkeypatch
):
    _install(monkeypatch, fake_platform)
    catalog_path, _jsonl = _run_full_lifecycle(cli_runner, tmp_path, synthetic_tree)

    scan_kinds = [
        kind for _at, _actor, kind, subject, _detail in _events_rows(catalog_path)
        if subject == SLUG and kind in ("scan-open", "scan")
    ]
    assert "scan-open" in scan_kinds  # open transition
    assert "scan" in scan_kinds  # complete transition
