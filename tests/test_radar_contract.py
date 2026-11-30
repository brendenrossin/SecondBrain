"""Spec 010 — Radar contract: SecondBrain's mirrors vs the committed copy of Radar's v1 schema."""

import copy
import json
from pathlib import Path

import pytest

from secondbrain.radar import contract
from secondbrain.radar.contract import check_contract

SCHEMA = json.loads((Path(__file__).parent / "fixtures/radar/v1.schema.json").read_text())


def _schema() -> dict:
    return copy.deepcopy(SCHEMA)


def _prop(schema: dict, pointer: str, field: str) -> dict:
    return contract._resolve(schema, pointer)["properties"][field]


def test_models_match_the_pinned_schema():
    assert SCHEMA["version"] == "v1"
    assert check_contract(_schema()) == []


@pytest.mark.parametrize(
    "pointer", ["/responses/ToolPage/$defs/ToolSummary", "/responses/Changes/$defs/ToolSummary"]
)
def test_removed_required_field_is_reported_in_every_copy(pointer):
    schema = _schema()
    contract._resolve(schema, pointer)["required"].remove("slug")
    assert "ToolSummary.slug" in check_contract(schema)


def test_type_drift_is_reported():
    schema = _schema()
    _prop(schema, "/responses/ToolPage/$defs/ToolSummary", "stars").clear()
    _prop(schema, "/responses/ToolPage/$defs/ToolSummary", "stars")["type"] = "string"
    assert "ToolSummary.stars" in check_contract(schema)


def test_nullability_drift_is_reported():
    schema = _schema()
    prop = _prop(schema, "/responses/ToolPage/$defs/ToolSummary", "name")
    prop.pop("type")
    prop["anyOf"] = [{"type": "string"}, {"type": "null"}]
    assert "ToolSummary.name" in check_contract(schema)


@pytest.mark.parametrize(
    ("pointer", "field", "label"),
    [
        ("/responses/ToolPage/$defs/ToolSummary", "maturity", "ToolSummary.maturity"),
        ("/responses/Changes/$defs/ChangeItem", "to_level", "ChangeItem.to_level"),
        ("/responses/Changes/$defs/ChangeItem", "from_level", "ChangeItem.from_level"),
    ],
)
def test_enum_drift_is_reported_wherever_the_enum_appears(pointer, field, label):
    schema = _schema()
    _prop(schema, pointer, field)["anyOf"][0]["enum"].append("lukewarm")
    assert label in check_contract(schema)


def test_new_origin_value_is_not_drift():
    """`origin` is a plain str in SecondBrain on purpose: a new Radar origin can't break the page."""
    schema = _schema()
    _prop(schema, "/responses/ToolPage/$defs/ToolSummary", "origin")["enum"].append("imported")
    assert check_contract(schema) == []
