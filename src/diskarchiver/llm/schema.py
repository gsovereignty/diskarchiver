"""The SINGLE FR-C4 output-schema source (RESEARCH Pattern 2 / D3-05).

The selection and placement output shapes are defined here ONCE, as flat,
closed-enum field lists with ``rationale`` first (a free-text scratchpad, Q-16)
and ``confidence`` / ``needs_review`` last. Both a GBNF grammar
(:func:`to_gbnf`) and a JSON-schema (:func:`to_json_schema`) are *generated* from
that one source — neither is hand-written, so the two constrained-decoding
artifacts can never drift from the schema or from each other.

The closed vocabularies are IMPORTED from the modules that already own them —
``selection.rules.SKIP_REASONS`` and ``classify.placement_rules.NINE_BUCKETS``
— so there is exactly one vocabulary source (editing a bucket set changes the
generated artifacts). Only structural/enum fields are constrained; ``rationale``
and ``dest_path_suggestion`` stay free strings (Pitfall 3: over-tight grammars
degrade answer quality; keep the reasoning field free).
"""

from __future__ import annotations

from dataclasses import dataclass

from diskarchiver.classify.placement_rules import NINE_BUCKETS
from diskarchiver.selection.rules import SKIP_REASONS


@dataclass(frozen=True)
class Field:
    """One flat schema field. ``kind`` ∈ {string, enum, number, boolean}.

    ``enum`` holds the closed value set (may include ``None`` ⇒ JSON null) for
    ``kind == "enum"``. ``minimum``/``maximum`` bound a ``number``. ``free`` marks
    a string the grammar should NOT constrain beyond "a JSON string".
    """

    name: str
    kind: str
    enum: tuple = ()
    minimum: float | None = None
    maximum: float | None = None
    free: bool = False


# Schema = an ordered tuple of Field (order is rendered into the prompt + grammar).
Schema = tuple[Field, ...]

#: selection skip_reason enum = the FR-C9 vocabulary (sorted) + null (keep-default
#: emits null). Sorted for a deterministic grammar; None appended last.
_SKIP_REASON_ENUM: tuple = (*sorted(SKIP_REASONS), None)

#: placement category enum = the frozen nine buckets (sorted for determinism).
_CATEGORY_ENUM: tuple = tuple(sorted(NINE_BUCKETS))

#: FR-C4 selection schema (RESEARCH Pattern 2). rationale first; decision last.
#: SANCTIONED LITERAL (quick-260709-k2o): the field NAME below stays the byte
#: string "disposition" — it is rendered into the prompt schema block (feeds
#: prompt_version) and read by tree_verdict / the mock adapter; renaming it would
#: supersede live rows (FR-C5).
SELECTION_SCHEMA: Schema = (
    Field("rationale", "string", free=True),
    Field("disposition", "enum", enum=("keep", "skip")),
    Field("skip_reason", "enum", enum=_SKIP_REASON_ENUM),
    Field("confidence", "number", minimum=0, maximum=1),
    Field("needs_review", "boolean"),
)

#: FR-C4 placement schema (RESEARCH Pattern 2). category ∈ the frozen nine.
PLACEMENT_SCHEMA: Schema = (
    Field("rationale", "string", free=True),
    Field("category", "enum", enum=_CATEGORY_ENUM),
    Field("dest_path_suggestion", "string", free=True),
    Field("confidence", "number", minimum=0, maximum=1),
    Field("needs_review", "boolean"),
)

#: Stage → schema lookup (the only place a stage maps to its output shape).
_SCHEMA_BY_STAGE = {"disposition": SELECTION_SCHEMA, "placement": PLACEMENT_SCHEMA}


def schema_for(stage: str) -> Schema:
    """Return the FR-C4 schema for ``stage`` (``"disposition"`` | ``"placement"``).

    NOTE: the accepted ``stage`` token stays ``"disposition"`` (the renamed concept
    is "selection"; the stored/on-wire token migration is deferred, k2o).
    """
    try:
        return _SCHEMA_BY_STAGE[stage]
    except KeyError:
        raise ValueError(f"unknown classification stage: {stage!r}") from None


# ── JSON-schema generator ─────────────────────────────────────────────────────


def to_json_schema(schema: Schema) -> dict:
    """Generate a JSON-schema (draft-2020) object for ``schema``.

    ``additionalProperties`` is ``False`` and every field is ``required`` — the
    same closed shape the flat validator enforces, so the OpenAI-compatible
    ``response_format`` / Ollama ``format:`` artifact matches
    :func:`diskarchiver.llm.validate.validate` exactly.
    """
    properties: dict[str, dict] = {}
    for field in schema:
        if field.kind == "string":
            properties[field.name] = {"type": "string"}
        elif field.kind == "boolean":
            properties[field.name] = {"type": "boolean"}
        elif field.kind == "number":
            properties[field.name] = {
                "type": "number",
                "minimum": field.minimum,
                "maximum": field.maximum,
            }
        elif field.kind == "enum":
            # None → JSON null; keep declared order (already deterministic).
            properties[field.name] = {"enum": list(field.enum)}
        else:  # pragma: no cover - guarded by construction
            raise ValueError(f"unknown field kind: {field.kind!r}")
    return {
        "type": "object",
        "additionalProperties": False,
        "required": [f.name for f in schema],
        "properties": properties,
    }


# ── GBNF generator ────────────────────────────────────────────────────────────

# Shared JSON terminals used by any generated grammar (llama.cpp / Ollama GBNF).
_GBNF_PRELUDE = """
ws      ::= ([ \\t\\n] ws)?
string  ::= "\\"" ([^"\\\\] | "\\\\" .)* "\\""
number  ::= "-"? ([0-9] | [1-9] [0-9]*) ("." [0-9]+)? ([eE] [-+]? [0-9]+)?
boolean ::= "true" | "false"
""".strip()


def _gbnf_enum_rule(field: Field) -> str:
    """Render a GBNF alternation for an enum field (None → the ``null`` literal)."""
    alts = []
    for value in field.enum:
        if value is None:
            alts.append("null")
        else:
            alts.append(f'"\\"{value}\\""')
    return f"{field.name} ::= " + " | ".join(alts)


def to_gbnf(schema: Schema) -> str:
    """Generate a GBNF grammar constraining ``schema`` (structural/enum only).

    Free-text fields (``rationale``, ``dest_path_suggestion``) map to the generic
    ``string`` terminal — the model reasons freely there (Pitfall 3). Enum fields
    become closed alternations; ``confidence`` is a JSON number (GBNF cannot
    express the 0..1 bound — the flat validator enforces the range post-hoc).
    The output is a pure function of ``schema``: change the enum → change the
    grammar.
    """
    enum_rules: list[str] = []
    members: list[str] = []
    for field in schema:
        key = f'"\\"{field.name}\\""'
        if field.kind == "enum":
            enum_rules.append(_gbnf_enum_rule(field))
            value_rule = field.name
        elif field.kind == "number":
            value_rule = "number"
        elif field.kind == "boolean":
            value_rule = "boolean"
        else:  # string / free text
            value_rule = "string"
        members.append(f'{key} ws ":" ws {value_rule}')

    body = ' ws "," ws '.join(members)
    root = f'root ::= "{{" ws {body} ws "}}" ws'
    parts = [root, *enum_rules, _GBNF_PRELUDE]
    return "\n".join(parts) + "\n"
