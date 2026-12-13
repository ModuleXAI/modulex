"""LLM and Agent execution must use the same prompt the author sees in Canvas."""
from copy import deepcopy
from unittest.mock import AsyncMock

from langchain_core.messages import AIMessage
import pytest

from app.models.workflow_schemas import NodeDefinition
from app.services import workflow_engine as engine


@pytest.mark.parametrize("kind", ["llm", "agent"])
@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        ({"user_prompt": "Read {{record.title}}"}, "Read Orchard"),
        ({"prompt_template": "Check {{record.title}}"}, "Check Orchard"),
        ({"user_prompt": "Current {{record.title}}", "prompt_template": "Old"}, "Current Orchard"),
        ({"prompt_template": "Old {{record.title}}", "user_prompt": None}, "Old Orchard"),
        ({"prompt_template": "Old {{record.title}}", "user_prompt": ""}, "Old Orchard"),
        ({"input_keys": ["legacy"]}, "Legacy input"),
        ({}, "Fallback"),
    ],
)
async def test_prompt_reaches_model_without_changing_source(monkeypatch, kind, fields, expected):
    model = AsyncMock()
    model.ainvoke.return_value = AIMessage(content="Generated")
    monkeypatch.setattr(engine, "initialize_llm", AsyncMock(return_value=(model, {})))
    monkeypatch.setattr(engine, "record_llm_usage", AsyncMock())
    config = {
        "llm": {"integration_name": "local_model", "model_id": "offline-test", "provider_id": "openai"},
        "system_prompt": "Inspect {{record.title}}",
        **fields,
    }
    source = {"id": "prompt", "type": kind, "x": 100, "y": 100, f"{kind}_config": config}
    initial = deepcopy(source)
    node = NodeDefinition.model_validate(source)
    factory = engine.NodeFunctionFactory(None, "workspace", "author")
    build = factory._create_agent_node if kind == "agent" else factory._create_llm_node
    run = await build(node)
    result = await run({"record": {"title": "Orchard"}, "input": "Fallback", "legacy": "Legacy input"})
    assert result["prompt"] == "Generated"
    # Agents append the reply to this list after the call. Check the two input messages.
    messages = model.ainvoke.await_args.args[0][:2]
    assert [item.content for item in messages] == ["Inspect Orchard", expected]
    assert source == initial
