"""Test the shapes of workflow data used by the API, Canvas and Composer."""
from copy import deepcopy

import pytest

from app.models.workflow_schemas import NODE_TYPE_TO_CONFIG_FIELD, NodeDefinition
from app.services.composer.composer_tools import _sanitize_node_configs
from app.services.workflow_edit_ops import apply_operations
from app.services.workflow_graph_projection import node_config


def prompt(text):
    return {"llm": {"integration_name": "local_model", "model_id": "offline-test", "provider_id": "openai"},
            "system_prompt": "Read the sample.", "user_prompt": text}


@pytest.mark.parametrize("kind,field", NODE_TYPE_TO_CONFIG_FIELD.items())
def test_read_preserves_a_sole_config_and_discards_only_duplicates(kind, field):
    settings = {"sample": 42}
    for raw in [{field: settings}, {"config": settings}, {"config": {field: settings}},
                {"config": {field: settings}, field: {"stale": True}}]:
        graph = {"nodes": [{"type": kind, **deepcopy(raw)}]}
        clean = _sanitize_node_configs(graph)
        assert clean["nodes"] == [{"type": kind, "config": {field: settings}}]
        before = deepcopy(clean)
        assert _sanitize_node_configs(clean) == before
        assert node_config(graph["nodes"][0]) == settings


@pytest.mark.parametrize("kind", ["llm", "agent"])
@pytest.mark.parametrize("shape", ["named", "flat", "nested", "duplicate"])
def test_edit_and_run_read_the_same_configuration(kind, shape):
    field = kind + "_config"
    current = prompt("Current")
    data = {
        "named": {field: current},
        "flat": {"config": current},
        "nested": {"config": {field: current}},
        "duplicate": {"config": {field: current}, field: prompt("Stale")},
    }[shape]
    source = {"id": "chat", "type": kind, "x": 250, "y": 100, **data}
    initial = deepcopy(source)
    assert node_config(source) == current
    assert getattr(NodeDefinition.model_validate(source), field).user_prompt == "Current"
    assert source == initial
    edited, _ = apply_operations({"nodes": [source]}, [
        {"op": "update_node", "id": "chat", "config": {"system_prompt": "Updated instructions."}},
        {"op": "set_node_field", "id": "chat", "field": "user_prompt", "value": "Edited"},
    ])
    assert source == initial
    expected = {**current, "system_prompt": "Updated instructions.", "user_prompt": "Edited"}
    assert node_config(edited["nodes"][0]) == expected
    saved = _sanitize_node_configs(edited)["nodes"][0]
    assert saved["config"][field] == expected and field not in saved
    assert getattr(NodeDefinition.model_validate(saved), field).user_prompt == "Edited"
    assert field not in saved


def test_replacing_the_node_settings_retains_sibling_fields():
    source = {"id": "chat", "type": "llm", "config": {"llm_config": prompt("Original"), "sibling": True}}
    edited, _ = apply_operations({"nodes": [source]}, [
        {"op": "update_node", "id": "chat", "config": {"other": 1}, "merge": False},
    ])
    node = edited["nodes"][0]
    assert node["config"] == {"llm_config": {"other": 1}, "sibling": True}
    assert "llm_config" not in node


@pytest.mark.parametrize("kind", ["llm", "agent"])
@pytest.mark.parametrize("op", ["update_node", "set_node_field"])
@pytest.mark.parametrize(
    ("field", "value"),
    [("prompt_template", "Older client edit"), ("user_prompt", ""), ("user_prompt", "New edit")],
)
def test_composer_updates_the_prompt_without_reviving_a_stale_alias(kind, op, field, value):
    key = kind + "_config"
    source = {"id": "chat", "type": kind, "config": {key: {**prompt("Current"), "prompt_template": "Old"}}}
    change = {"config": {field: value}} if op == "update_node" else {"field": field, "value": value}
    edited, _ = apply_operations({"nodes": [source]}, [{"id": "chat", "op": op, **change}])
    settings = node_config(edited["nodes"][0])
    assert settings["user_prompt"] == settings["prompt_template"] == value
    assert settings["llm"] == source["config"][key]["llm"]


def test_the_editor_and_composer_offer_the_current_prompt_key():
    import json
    from pathlib import Path

    from app.api.workflows import NODE_DEFAULT_SCHEMAS

    source = Path(__file__).resolve().parents[3] / "data" / "ai_knowledge" / "static_knowledge.json"
    entries = json.loads(source.read_text())["workflow_schema"]["node_types"]
    for kind in ("llm", "agent"):
        node = next(entry for entry in entries if entry["type"] == kind)
        assert "user_prompt" in node["config_schema"] and "user_prompt" in node["optional_fields"]
        assert "prompt_template" not in node["config_schema"]
        assert "user_prompt" in NODE_DEFAULT_SCHEMAS[kind]["default_schema"][kind + "_config"]
    router = next(entry for entry in entries if entry["type"] == "llm_router")
    assert "prompt_template" in router["config_schema"]
