"""Functional unit tests for the OpenRouter BYOK LLM provider.

These verify that `workflow_engine.initialize_llm` (the sole production
LLM-init path) routes `integration_name="openrouter"` through ChatOpenAI
pointed at the OpenRouter gateway: it must (1) inject
`base_url="https://openrouter.ai/api/v1"` and (2) force the `"openai:"`
provider prefix so OpenRouter slugs containing "/" are not misparsed.

`init_chat_model`, credential resolution, and model resolution are mocked,
so these tests assert the kwargs we construct — not live network behaviour.
"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.models.workflow_schemas import LLMConfig
from app.services import workflow_engine


def _byok_cred(api_key: str) -> dict:
    """Shape returned by get_credential_for_integration for an api_key BYOK."""
    return {
        "auth_data": {"api_key": api_key},
        "auth_type": "api_key",
        "credential_id": "cred-1",
        "is_modulex_key": False,
    }


async def _run_initialize_llm(cfg: LLMConfig, cred: dict, resolved_model: str):
    """Invoke initialize_llm with all external deps mocked; return the
    init_chat_model mock so callers can assert on its call args."""
    with patch.object(
        workflow_engine,
        "get_credential_for_integration",
        new=AsyncMock(return_value=cred),
    ), patch.object(
        workflow_engine, "resolve_model_name", return_value=resolved_model
    ), patch.object(
        workflow_engine, "init_chat_model", return_value=MagicMock()
    ) as mock_init:
        await workflow_engine.initialize_llm(
            cfg, db=MagicMock(), organization_id="org-1", user_id="user-1"
        )
    return mock_init


@pytest.mark.asyncio
async def test_openrouter_injects_base_url_and_openai_prefix():
    cfg = LLMConfig(
        integration_name="openrouter",
        provider_id="openai",
        model_id="anthropic/claude-3.7-sonnet",
    )
    mock_init = await _run_initialize_llm(
        cfg, _byok_cred("sk-or-v1-abc123abc123abc123abc"),
        resolved_model="anthropic/claude-3.7-sonnet",
    )

    args, kwargs = mock_init.call_args
    assert args[0] == "openai:anthropic/claude-3.7-sonnet"
    assert kwargs.get("base_url") == "https://openrouter.ai/api/v1"
    assert kwargs.get("api_key") == "sk-or-v1-abc123abc123abc123abc"
    # Must not leak Bedrock-only kwargs onto the OpenAI-compatible client.
    assert "aws_access_key_id" not in kwargs
    assert "region_name" not in kwargs


@pytest.mark.asyncio
async def test_openrouter_handles_multi_segment_slug():
    cfg = LLMConfig(
        integration_name="openrouter",
        provider_id="openai",
        model_id="meta-llama/llama-3.3-70b-instruct",
    )
    mock_init = await _run_initialize_llm(
        cfg, _byok_cred("sk-or-v1-zzz999zzz999zzz999zzz"),
        resolved_model="meta-llama/llama-3.3-70b-instruct",
    )

    args, _ = mock_init.call_args
    # The slug is preserved verbatim after the forced "openai:" prefix —
    # not truncated at the slash or misrouted to a "meta-llama" provider.
    assert args[0] == "openai:meta-llama/llama-3.3-70b-instruct"


@pytest.mark.asyncio
async def test_openrouter_prefix_forced_even_if_provider_id_misset():
    """Guard keys on integration_name and forces the openai prefix, so an
    accidental provider_id="openrouter" in the node config still works."""
    cfg = LLMConfig(
        integration_name="openrouter",
        provider_id="openrouter",  # deliberately "wrong"
        model_id="openai/gpt-4o-mini",
    )
    mock_init = await _run_initialize_llm(
        cfg, _byok_cred("sk-or-v1-aaa111aaa111aaa111aaa"),
        resolved_model="openai/gpt-4o-mini",
    )

    args, kwargs = mock_init.call_args
    assert args[0] == "openai:openai/gpt-4o-mini"
    assert kwargs.get("base_url") == "https://openrouter.ai/api/v1"
