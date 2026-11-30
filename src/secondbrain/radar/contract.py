"""Check SecondBrain's Radar mirrors against a copy of Radar's v1 schema (spec 010, Design §3).

``check_contract(schema)`` returns one ``"<Def>.<field>"`` entry per mismatch:
- a field the model requires that the schema doesn't require;
- a JSON type Radar may send that the model doesn't accept (``null`` included);
- an enum whose values differ.

``maturity_history``, ``my_call_history`` and ``untrusted`` are untyped objects in Radar's schema,
so the loose models SecondBrain uses for them aren't covered here. ``facts`` is a free-form map
(``dict[str, Any]`` on our side), so its value types aren't compared either.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from secondbrain.radar.models import (
    RadarChangeItem,
    RadarChanges,
    RadarHealth,
    RadarSighting,
    RadarStageHealth,
    RadarToolDetail,
    RadarToolPage,
    RadarToolSummary,
)

# (Radar definition name, JSON pointer, SecondBrain model). Every copy of ToolSummary is checked.
MAPPING: tuple[tuple[str, str, type[BaseModel]], ...] = (
    ("Health", "/responses/Health", RadarHealth),
    ("StageHealth", "/responses/Health/$defs/StageHealth", RadarStageHealth),
    ("ToolPage", "/responses/ToolPage", RadarToolPage),
    ("ToolSummary", "/responses/ToolPage/$defs/ToolSummary", RadarToolSummary),
    ("ToolSummary", "/responses/Changes/$defs/ToolSummary", RadarToolSummary),
    ("Changes", "/responses/Changes", RadarChanges),
    ("ChangeItem", "/responses/Changes/$defs/ChangeItem", RadarChangeItem),
    ("ToolDetail", "/responses/ToolDetail", RadarToolDetail),
    ("SightingOut", "/responses/ToolDetail/$defs/SightingOut", RadarSighting),
)

_UNTYPED = {"maturity_history", "my_call_history", "untrusted", "facts"}


def _resolve(doc: dict[str, Any], pointer: str) -> dict[str, Any]:
    node: Any = doc
    for part in pointer.strip("/").split("/"):
        node = node[part]
    if not isinstance(node, dict):
        raise TypeError(pointer)
    return node


def _shape(prop: dict[str, Any]) -> tuple[set[str], frozenset[str] | None]:
    """The JSON types a property allows and its enum values (None when it has no enum)."""
    branches = prop.get("anyOf", [prop])
    types: set[str] = set()
    enum: set[str] | None = None
    for branch in branches:
        if "$ref" in branch:
            types.add("object")
            continue
        branch_type = branch.get("type")
        if isinstance(branch_type, list):
            types.update(branch_type)
        elif branch_type:
            types.add(branch_type)
        if "enum" in branch:
            enum = (enum or set()) | {str(v) for v in branch["enum"]}
    return types, frozenset(enum) if enum is not None else None


def _accepts(model_types: set[str], schema_types: set[str]) -> bool:
    widened = set(model_types)
    if "number" in widened:
        widened.add("integer")
    return schema_types <= widened


def check_contract(schema: dict[str, Any]) -> list[str]:
    """Every mismatch between the SecondBrain mirrors and ``schema`` (empty means compatible)."""
    problems: list[str] = []
    if schema.get("version") != "v1":
        problems.append(f"version {schema.get('version')!r}")
    for def_name, pointer, model in MAPPING:
        try:
            definition = _resolve(schema, pointer)
        except (KeyError, TypeError):
            problems.append(f"{def_name} missing at {pointer}")
            continue
        props = definition.get("properties", {})
        required = set(definition.get("required", []))
        model_props = model.model_json_schema()["properties"]
        for name, field in model.model_fields.items():
            label = f"{def_name}.{name}"
            if field.is_required() and name not in required:
                problems.append(label)
                continue
            if name in _UNTYPED or name not in props:
                continue
            schema_types, schema_enum = _shape(props[name])
            model_types, model_enum = _shape(model_props[name])
            enum_drift = model_enum is not None and schema_enum != model_enum
            if not _accepts(model_types, schema_types) or enum_drift:
                problems.append(label)
    return sorted(set(problems))
