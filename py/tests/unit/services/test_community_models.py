"""Offline catalog and request checks. No user credentials or provider calls."""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from langchain_core.messages import HumanMessage

from app.models.workflow_schemas import LLMConfig
from app.services import workflow_engine
from app.services.model_resolution_service import ModelResolutionService


def lookup(city: str) -> str:
    """Return the forecast for a city."""
    return city


async def initialize(integration, model_id, region="us-east-1"):
    provider = "openai" if integration == "openrouter" else integration
    config = LLMConfig(
        integration_name=integration, provider_id=provider,
        model_id=model_id, temperature=0.4,
    )
    auth = {"api_key": "offline-test"}
    if integration == "bedrock":
        auth = {"aws_access_key_id": "offline", "aws_secret_access_key": "offline",
                "region_name": region}
    with patch.object(workflow_engine, "get_credential_for_integration",
                      AsyncMock(return_value={"auth_data": auth})):
        llm, _ = await workflow_engine.initialize_llm(
            config, db=MagicMock(), organization_id="test", user_id="test", max_tokens=32000,
        )
    return llm


@pytest.mark.parametrize("integration", [
    "openrouter", "openai", "anthropic", "bedrock", "gemini", "xai",
])
def test_catalog_routes_and_defaults(integration):
    catalog = ModelResolutionService()
    models = catalog.get_integration_info(integration)["models"]
    by_id = {m["id"]: m for m in models}
    assert len(by_id) == len(models)
    default = catalog.get_default_composer_llm(integration)["model_id"]
    assert by_id[default].get("status", "healthy") == "healthy"
    for m in models:
        target = by_id[m.get("replacement_id", m["id"])]
        if "replacement_id" in m:
            assert target.get("status", "healthy") == "healthy"
        assert catalog.resolve_model_name(integration, m["id"]) == target["body_extra"]["model"]
        if integration == "openrouter":
            assert m["provider_id"] == "openai"
            assert "/" in m["id"] and m["body_extra"]["model"] == m["id"]
            if m["id"].endswith(":free"):
                assert "free" in m["display_name"].lower()
                assert m["input_usd_per_1m_tokens"] == m["output_usd_per_1m_tokens"] == 0


@pytest.mark.parametrize("integration,model", [
    ("openai", "o3-pro"), ("openrouter", "openai/gpt-5-chat"),
    ("openrouter", "custom/custom-id"),
])
def test_no_implicit_paid_fallback(integration, model):
    catalog = ModelResolutionService()
    assert catalog.resolve_effective_model_id(integration, model) == model
    assert catalog.resolve_model_name(integration, model) == model


@pytest.mark.parametrize("model", [
    "gpt-6.3-astra", "gpt-6.2-sol", "gpt-6.1-terra", "gpt-6-luna",
])
async def test_direct_openai_uses_stateless_responses_with_tools(model):
    llm = await initialize("openai", model)
    payload = llm._get_request_payload([HumanMessage(content="Forecast?")], **llm.bind_tools([lookup]).kwargs)
    assert payload["model"] == model and payload["store"] is False
    assert "temperature" not in payload
    assert payload["input"] and payload["max_output_tokens"] == 32000
    assert payload["tools"][0]["name"] == "lookup"


@pytest.mark.parametrize("model", [
    "openai/gpt-6.3-astra", "anthropic/claude-sonnet-5.5", "google/gemini-4-neon",
    "openai/gpt-5.4-mini",
])
async def test_gateway_uses_chat_with_namespaced_id(model):
    llm = await initialize("openrouter", model)
    payload = llm._get_request_payload([HumanMessage(content="Forecast?")], **llm.bind_tools([lookup]).kwargs)
    assert llm.openai_api_base == "https://openrouter.ai/api/v1"
    assert payload["model"] == model and payload["messages"]
    assert payload["tools"][0]["function"]["name"] == "lookup"
    assert "temperature" not in payload and "store" not in payload


async def test_gateway_keeps_sampling_and_respects_output_limit():
    llm = await initialize("openrouter", "google/gemma-4-31b-it")
    assert llm.max_tokens == 16384
    assert llm.temperature == 0.4


async def test_free_route_keeps_suffix_through_client_serialization():
    model = "google/gemma-4-31b-it:free"
    llm = await initialize("openrouter", model)
    payload = llm._get_request_payload([HumanMessage(content="Hello")])
    assert payload["model"] == model
    assert llm.openai_api_base == "https://openrouter.ai/api/v1"


async def test_native_anthropic_slug_and_sampling():
    llm = await initialize("anthropic", "claude-opus-5.5")
    payload = llm._get_request_payload([HumanMessage(content="Hello")])
    assert payload["model"] == "claude-opus-5-5"
    assert "temperature" not in payload


@pytest.mark.parametrize("model,target", [
    ("gemini-2.5-pro", "gemini-3.8-flash"),
    ("gemini-2.5-flash", "gemini-3.5-flash-lite"),
    ("gemini-4-carbon", "gemini-4-carbon"),
])
async def test_google_replacements_and_sampling(model, target):
    llm = await initialize("gemini", model)
    assert llm.model.removeprefix("models/") == target
    assert llm.temperature is None


async def test_grok_uses_direct_client():
    llm = await initialize("xai", "grok-4.7")
    assert llm.model_name == "grok-4.7"
    assert llm.temperature == 0.4


@pytest.mark.parametrize("region,profile", [
    ("us-east-1", "us"), ("eu-west-1", "eu"), ("ap-northeast-1", "jp"),
    ("ap-southeast-2", "au"), ("ca-central-1", "ca"),
])
async def test_bedrock_uses_geographic_profiles(region, profile):
    with patch("langchain_aws.ChatBedrockConverse") as build:
        await initialize("bedrock", "bedrock-claude-sonnet-5.5", region)
    assert build.call_args.kwargs["model_id"] == f"{profile}.anthropic.claude-sonnet-5-5"
    assert "temperature" not in build.call_args.kwargs


async def test_bedrock_does_not_switch_to_global():
    with patch("langchain_aws.ChatBedrockConverse") as build, pytest.raises(ValueError, match="region"):
        await initialize("bedrock", "bedrock-claude-fable-5.2", "eu-west-1")
    build.assert_not_called()
