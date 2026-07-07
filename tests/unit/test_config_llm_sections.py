"""Config wiring for the ``[llm]`` and ``[classify]`` TOML tables (03-04 Task 4).

The config-selected provider (``get_provider(config)``), the placement excerpt
size (``read_excerpt``, 03-05) and the D3-11 thresholds (``run_tier2``, 03-05)
must reach the real CLI path from on-disk config — not fabricated test dicts. The
two tables load through the EXISTING single ``config.load`` / ``_overlay``
mechanism (the same code path ``pipeline`` uses), never a bespoke parser.
"""

from __future__ import annotations

from dataclasses import fields

from diskarchiver import config as config_mod


def _write_toml(tmp_path, body: str):
    path = tmp_path / "diskarchiver.toml"
    path.write_text(body, encoding="utf-8")
    return path


def test_llm_and_classify_tables_round_trip(tmp_path):
    path = _write_toml(
        tmp_path,
        """
        [llm]
        provider = "mock"
        host = "localhost:11434"

        [classify]
        placement_excerpt_kb = 4
        placement_min_confidence = 0.7
        """,
    )
    cfg = config_mod.load(str(path))
    assert cfg.llm["provider"] == "mock"
    assert cfg.llm["host"] == "localhost:11434"
    assert cfg.classify["placement_excerpt_kb"] == 4
    assert cfg.classify["placement_min_confidence"] == 0.7


def test_absent_tables_yield_empty_dicts_no_crash(tmp_path):
    path = _write_toml(tmp_path, 'catalog_path = "x.sqlite"\n')
    cfg = config_mod.load(str(path))
    assert cfg.llm == {}
    assert cfg.classify == {}


def test_defaults_are_empty_dicts_with_no_file():
    cfg = config_mod.Config()
    assert cfg.llm == {}
    assert cfg.classify == {}
    # each Config gets its OWN dict (default_factory), never a shared mutable.
    other = config_mod.Config()
    cfg.llm["provider"] = "mock"
    assert other.llm == {}


def test_fields_declared_like_pipeline():
    by_name = {f.name: f for f in fields(config_mod.Config)}
    for name in ("llm", "classify"):
        assert name in by_name
        # a generic dict with a default_factory, exactly like `pipeline`.
        assert by_name[name].default_factory is not None
        assert by_name[name].default_factory() == {}


def test_merge_reuses_overlay_not_a_new_parsing_path(tmp_path, monkeypatch):
    calls = []
    real_overlay = config_mod._overlay

    def spy(base, override):
        calls.append(dict(override))
        return real_overlay(base, override)

    monkeypatch.setattr(config_mod, "_overlay", spy)
    path = _write_toml(
        tmp_path,
        """
        [llm]
        provider = "ollama"

        [classify]
        placement_excerpt_kb = 8
        """,
    )
    cfg = config_mod.load(str(path))
    # the SAME _overlay used for pipeline handled llm + classify (no parallel path).
    assert {"provider": "ollama"} in calls
    assert {"placement_excerpt_kb": 8} in calls
    assert cfg.llm["provider"] == "ollama"
