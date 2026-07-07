"""Unit tests for the single FR-C4 schema source, its generators, the zero-dep
validator (03-04 Task 2) and the parse→repair→single→review retry ladder
(03-04 Task 3).

Schema/validate tests are selectable with ``-k "schema or validate"``; retry
tests with ``-k retry``.
"""

from __future__ import annotations

import pytest

from diskarchiver.classify.placement_rules import NINE_BUCKETS
from diskarchiver.disposition.rules import SKIP_REASONS
from diskarchiver.llm import schema as sch
from diskarchiver.llm.validate import SchemaError, validate

# ── schema source + generators ───────────────────────────────────────────────


def test_schema_rationale_is_first_and_decision_last():
    disp = [f.name for f in sch.DISPOSITION_SCHEMA]
    place = [f.name for f in sch.PLACEMENT_SCHEMA]
    assert disp[0] == "rationale"
    assert disp[-2:] == ["confidence", "needs_review"]
    assert place[0] == "rationale"
    assert place[-2:] == ["confidence", "needs_review"]


def test_schema_vocab_is_single_source_not_a_copy():
    # disposition skip_reason enum is exactly SKIP_REASONS (+ null); no hand copy.
    field = {f.name: f for f in sch.DISPOSITION_SCHEMA}["skip_reason"]
    assert set(v for v in field.enum if v is not None) == set(SKIP_REASONS)
    assert None in field.enum
    # placement category enum is exactly the frozen nine buckets.
    cat = {f.name: f for f in sch.PLACEMENT_SCHEMA}["category"]
    assert set(cat.enum) == set(NINE_BUCKETS)


def test_schema_json_schema_derives_category_enum_from_nine_buckets():
    js = sch.to_json_schema(sch.PLACEMENT_SCHEMA)
    assert js["type"] == "object"
    assert js["additionalProperties"] is False
    assert js["properties"]["category"]["enum"] == sorted(NINE_BUCKETS)
    assert js["properties"]["confidence"]["minimum"] == 0
    assert js["properties"]["confidence"]["maximum"] == 1
    assert set(js["required"]) == {f.name for f in sch.PLACEMENT_SCHEMA}


def test_schema_gbnf_contains_every_bucket_and_tracks_the_set():
    gbnf = sch.to_gbnf(sch.PLACEMENT_SCHEMA)
    # GBNF encodes a JSON-string literal with escaped quotes: \"documents\".
    for bucket in NINE_BUCKETS:
        assert f'\\"{bucket}\\"' in gbnf
    # a schema built with an extra enum value yields a DIFFERENT grammar — the
    # artifacts are a pure function of the schema, so editing the vocab changes them.
    fields = list(sch.PLACEMENT_SCHEMA)
    idx = [i for i, f in enumerate(fields) if f.name == "category"][0]
    fields[idx] = sch.Field(name="category", kind="enum", enum=(*fields[idx].enum, "newbucket"))
    assert sch.to_gbnf(tuple(fields)) != gbnf
    assert '\\"newbucket\\"' in sch.to_gbnf(tuple(fields))


def test_schema_gbnf_leaves_rationale_free_text():
    gbnf = sch.to_gbnf(sch.DISPOSITION_SCHEMA)
    # rationale maps to the generic json string rule, not an enum alternation.
    assert "rationale" in gbnf
    assert '\\"keep\\"' in gbnf and '\\"skip\\"' in gbnf  # the enum IS constrained


# ── zero-dep validator ───────────────────────────────────────────────────────


def _valid_disposition():
    return {
        "rationale": "looks like OS scaffolding",
        "disposition": "skip",
        "skip_reason": "os",
        "confidence": 0.91,
        "needs_review": False,
    }


def _valid_placement():
    return {
        "rationale": "a scanned lease",
        "category": "documents",
        "dest_path_suggestion": "documents/legal",
        "confidence": 0.8,
        "needs_review": False,
    }


def test_validate_accepts_well_formed_objects():
    assert validate(_valid_disposition(), sch.DISPOSITION_SCHEMA)
    assert validate(_valid_placement(), sch.PLACEMENT_SCHEMA)
    # skip_reason may be null (the enum includes None).
    keep = _valid_disposition()
    keep.update(disposition="keep", skip_reason=None)
    assert validate(keep, sch.DISPOSITION_SCHEMA)


def test_validate_rejects_out_of_enum_category():
    bad = _valid_placement()
    bad["category"] = "invented"
    with pytest.raises(SchemaError):
        validate(bad, sch.PLACEMENT_SCHEMA)


def test_validate_rejects_out_of_enum_skip_reason():
    bad = _valid_disposition()
    bad["skip_reason"] = "because"
    with pytest.raises(SchemaError):
        validate(bad, sch.DISPOSITION_SCHEMA)


def test_validate_rejects_missing_required_field():
    bad = _valid_placement()
    del bad["confidence"]
    with pytest.raises(SchemaError):
        validate(bad, sch.PLACEMENT_SCHEMA)


def test_validate_rejects_confidence_out_of_range():
    for value in (1.5, -0.1):
        bad = _valid_disposition()
        bad["confidence"] = value
        with pytest.raises(SchemaError):
            validate(bad, sch.DISPOSITION_SCHEMA)


def test_validate_rejects_extra_key():
    bad = _valid_placement()
    bad["surprise"] = "extra"
    with pytest.raises(SchemaError):
        validate(bad, sch.PLACEMENT_SCHEMA)


def test_validate_rejects_bool_as_confidence_number():
    # bool is an int subclass — the validator must not accept True as a number.
    bad = _valid_disposition()
    bad["confidence"] = True
    with pytest.raises(SchemaError):
        validate(bad, sch.DISPOSITION_SCHEMA)


# ── parse→repair→single→review retry ladder (Task 3) ─────────────────────────


from diskarchiver.llm.adapters.mock import MockProvider  # noqa: E402
from diskarchiver.llm.retry import run_batch, run_ladder  # noqa: E402


def _disp_item(item_id: str, digest: str):
    return {"id": item_id, "stage": "disposition", "input_digest": digest}


def test_retry_valid_first_pass_returns_ok():
    provider = MockProvider()
    result = run_ladder(_disp_item("a", "dg-a"), provider, "disp-v1+x", "dg-a")
    assert result["status"] == "ok"
    assert result["needs_review"] is False
    assert result["attempts"] == 1
    assert result["input_digest"] == "dg-a"
    assert result["verdict"]["disposition"] == "keep"


def test_retry_persistently_malformed_routes_to_needs_review_reusing_digest():
    provider = MockProvider(malformed_ids={"x"})
    result = run_ladder(_disp_item("x", "dg-x"), provider, "disp-v1+x", "dg-x")

    # never dropped: exactly one needs_review result, no valid verdict.
    assert result["status"] == "needs_review"
    assert result["needs_review"] is True
    assert result["verdict"] is None
    # the SAME input_digest is reused across every attempt (Pitfall 6).
    assert result["input_digest"] == "dg-x"
    assert provider.seen_digests["x"] == "dg-x"
    # initial attempt + 2 repair attempts were made (the ladder tried to repair).
    assert result["attempts"] == 3


def test_retry_batch_falls_back_to_single_object_for_bad_item():
    items = [_disp_item("good", "dg1"), _disp_item("bad", "dg2")]
    provider = MockProvider(malformed_ids={"bad"})
    results = run_batch(items, provider, "disp-v1+x")

    # no drop, no duplicate: exactly one result per input item, keyed by id.
    assert [r["id"] for r in results] == ["good", "bad"]
    by_id = {r["id"]: r for r in results}
    assert by_id["good"]["status"] == "ok"
    assert by_id["bad"]["status"] == "needs_review"
    assert by_id["bad"]["input_digest"] == "dg2"
