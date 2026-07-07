"""A zero-dependency flat closed-enum validator for the FR-C4 schema (T-3-06).

Every probabilistic model output is untrusted: it MUST pass this gate before any
consumer can write it to the catalog. The schema is flat and closed-enum, so a
~30-line hand-rolled checker is sufficient — no ``jsonschema``/``pydantic``
dependency (RESEARCH: add one only if the schema ever grows nested). The checker
verifies presence, type, enum membership, numeric range, and — crucially —
rejects any unexpected extra key, so out-of-vocabulary output can never reach
``classifications.category``.
"""

from __future__ import annotations

from diskarchiver.llm.schema import Schema


class SchemaError(Exception):
    """A model output failed FR-C4 validation (routed to repair/review, never written)."""


def validate(obj: object, schema: Schema) -> dict:
    """Return ``obj`` if it exactly satisfies ``schema``, else raise :class:`SchemaError`.

    Rejects: a non-object, an unexpected extra key, a missing required field, a
    wrong type, an out-of-enum value, a number outside its ``[minimum, maximum]``
    range, and a ``bool`` where a number is required (``bool`` is an ``int``
    subclass — never a valid confidence).
    """
    if not isinstance(obj, dict):
        raise SchemaError(f"expected a JSON object, got {type(obj).__name__}")

    allowed = {f.name for f in schema}
    extra = set(obj) - allowed
    if extra:
        raise SchemaError(f"unexpected key(s): {sorted(extra)}")

    for field in schema:
        if field.name not in obj:
            raise SchemaError(f"missing required field: {field.name!r}")
        value = obj[field.name]

        if field.kind == "string":
            if not isinstance(value, str):
                raise SchemaError(f"{field.name!r} must be a string")
        elif field.kind == "boolean":
            if not isinstance(value, bool):
                raise SchemaError(f"{field.name!r} must be a boolean")
        elif field.kind == "number":
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise SchemaError(f"{field.name!r} must be a number")
            if not (field.minimum <= value <= field.maximum):
                raise SchemaError(
                    f"{field.name!r}={value} outside [{field.minimum}, {field.maximum}]"
                )
        elif field.kind == "enum":
            if value not in field.enum:
                raise SchemaError(
                    f"{field.name!r}={value!r} not in closed enum {field.enum}"
                )
        else:  # pragma: no cover - guarded by construction
            raise SchemaError(f"unknown field kind: {field.kind!r}")

    return obj
