"""Regression suite locking BYOK isolation across LLM providers.

The OpenRouter integration adds a `base_url` + `"openai:"` prefix guard in
`workflow_engine.initialize_llm`, keyed on `integration_name == "openrouter"`.
This suite guarantees that guard never leaks onto the existing BYOK paths:

  - direct OpenAI   -> ChatOpenAI, no base_url override, no prefix munging
  - direct Anthropic-> ChatAnthropic via init_chat_model, no base_url
  - direct Bedrock  -> ChatBedrockConverse (separate branch), no base_url
  - OpenRouter      -> base_url injected + "openai:" prefix

If a future change globally routes everything through OpenRouter (which would
401 users' own provider keys), these tests fail. Keep them green on every PR
touching workflow_engine.py or llm_provider_factory.py.
"""
from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.models.workflow_schemas import LLMConfig
from app.services import workflow_engine

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"


def _cred(auth_data: dict) -> dict:
    return {
        "auth_data": auth_data,
        "auth_type": "api_key",
        "credential_id": "cred-1",
        "is_modulex_key": False,
    }


async def _init_with_mocked_init_chat_model(cfg: LLMConfig, cred: dict, resolved: str):
    with patch.object(
        workflow_engine,
        "get_credential_for_integration",
        new=AsyncMock(return_value=cred),
    ), patch.object(
        workflow_engine, "resolve_model_name", return_value=resolved
    ), patch.object(
        workflow_engine, "init_chat_model", return_value=MagicMock()
    ) as mock_init:
        await workflow_engine.initialize_llm(
            cfg, db=MagicMock(), organization_id="org-1", user_id="user-1"
        )
    return mock_init


@pytest.mark.asyncio
async def test_byok_anthropic_not_rerouted():
    cfg = LLMConfig(
        integration_name="anthropic",
        provider_id="anthropic",
        model_id="claude-3-5-sonnet",
    )
    mock_init = await _init_with_mocked_init_chat_model(
        cfg, _cred({"api_key": "sk-ant-userkey0001userkey0001"}),
        resolved="claude-3-5-sonnet-20241022",
    )
    args, kwargs = mock_init.call_args
    assert args[0] == "anthropic:claude-3-5-sonnet-20241022"
    assert not args[0].startswith("openai:")
    assert "base_url" not in kwargs
    assert kwargs.get("api_key") == "sk-ant-userkey0001userkey0001"


@pytest.mark.asyncio
async def test_byok_openai_not_rerouted():
    cfg = LLMConfig(
        integration_name="openai",
        provider_id="openai",
        model_id="gpt-4o",
    )
    mock_init = await _init_with_mocked_init_chat_model(
        cfg, _cred({"api_key": "sk-useropenaikey0001useropenai"}),
        resolved="gpt-4o",
    )
    args, kwargs = mock_init.call_args
    assert args[0] == "openai:gpt-4o"
    assert "base_url" not in kwargs  # NOT pointed at OpenRouter
    assert kwargs.get("api_key") == "sk-useropenaikey0001useropenai"


@pytest.mark.asyncio
async def test_byok_openrouter_gets_base_url_and_prefix():
    cfg = LLMConfig(
        integration_name="openrouter",
        provider_id="openai",
        model_id="anthropic/claude-3.7-sonnet",
    )
    mock_init = await _init_with_mocked_init_chat_model(
        cfg, _cred({"api_key": "sk-or-v1-routerkey0001routerkey"}),
        resolved="anthropic/claude-3.7-sonnet",
    )
    args, kwargs = mock_init.call_args
    assert args[0] == "openai:anthropic/claude-3.7-sonnet"
    assert kwargs.get("base_url") == OPENROUTER_BASE_URL


@pytest.mark.asyncio
async def test_byok_bedrock_uses_separate_branch():
    cfg = LLMConfig(
        integration_name="bedrock",
        provider_id="bedrock",
        model_id="claude-sonnet-4-6",
    )
    cred = _cred({
        "aws_access_key_id": "AKIAEXAMPLE",
        "aws_secret_access_key": "secretexamplekey",
        "region_name": "us-east-1",
    })
    with patch.object(
        workflow_engine,
        "get_credential_for_integration",
        new=AsyncMock(return_value=cred),
    ), patch.object(
        workflow_engine, "resolve_model_name", return_value="anthropic.claude-sonnet-4-6"
    ), patch.object(
        workflow_engine, "init_chat_model"
    ) as mock_init, patch(
        "langchain_aws.ChatBedrockConverse", return_value=MagicMock()
    ) as mock_bedrock:
        await workflow_engine.initialize_llm(
            cfg, db=MagicMock(), organization_id="org-1", user_id="user-1"
        )

    # Bedrock takes the dedicated ChatBedrockConverse branch — never
    # init_chat_model, and never an OpenRouter base_url.
    mock_init.assert_not_called()
    mock_bedrock.assert_called_once()
    _, bedrock_kwargs = mock_bedrock.call_args
    assert "base_url" not in bedrock_kwargs
