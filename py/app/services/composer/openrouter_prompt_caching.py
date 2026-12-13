"""Bedrock-safe prompt caching for Claude served via OpenRouter /chat/completions.

The composer routes managed Claude through ChatOpenAI -> OpenRouter's OpenAI-compat
/chat/completions endpoint so OpenRouter `provider` routing works (and can pick the
Bedrock BYOK endpoint). AnthropicPromptCachingMiddleware can't be used there for two
reasons: (1) it only applies to ChatAnthropic, and (2) it sets a TOP-LEVEL cache_control
which OpenRouter restricts to the Anthropic provider — excluding Bedrock/Vertex.

This middleware adds ONLY an EXPLICIT per-block cache_control on the last block of the
system message. Per OpenRouter's docs, explicit per-block breakpoints are honored across
ALL Anthropic-compatible providers INCLUDING Bedrock. langchain_openai forwards
cache_control on content blocks unchanged, so it reaches the wire.

Scope note: caches the (static) system prompt — the largest stable block. Conversation-
prefix breakpoints could be added later for more savings.
"""
from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from langchain.agents.middleware.types import (
    AgentMiddleware,
    ModelCallResult,
    ModelRequest,
    ModelResponse,
)
from langchain_anthropic.middleware.prompt_caching import _tag_system_message

logger = logging.getLogger(__name__)


def _build_cache_control(ttl: str) -> dict:
    # OpenRouter: 5-minute ephemeral is the default (omit ttl); 1h is explicit.
    cc: dict = {"type": "ephemeral"}
    if ttl and ttl != "5m":
        cc["ttl"] = ttl
    return cc


def is_openrouter_anthropic_model(model: Any) -> bool:
    """True for a ChatOpenAI pointed at OpenRouter with an `anthropic/` slug (managed Claude)."""
    try:
        from langchain_openai import ChatOpenAI
    except Exception:
        return False
    return isinstance(model, ChatOpenAI) and str(
        getattr(model, "model_name", "") or ""
    ).startswith("anthropic/")


class OpenRouterClaudePromptCachingMiddleware(AgentMiddleware):
    """Explicit per-block cache_control on the system message for Anthropic-family models
    served via OpenRouter's OpenAI-compat endpoint (ChatOpenAI). Bedrock-safe."""

    def __init__(self, ttl: str = "5m") -> None:
        super().__init__()
        self._cache_control = _build_cache_control(ttl)

    def _apply(self, request: ModelRequest) -> ModelRequest:
        if not is_openrouter_anthropic_model(request.model):
            return request
        system_message = _tag_system_message(request.system_message, self._cache_control)
        if system_message is not request.system_message:
            return request.override(system_message=system_message)
        return request

    def wrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], ModelResponse],
    ) -> ModelCallResult:
        return handler(self._apply(request))

    async def awrap_model_call(
        self,
        request: ModelRequest,
        handler: Callable[[ModelRequest], Awaitable[ModelResponse]],
    ) -> ModelCallResult:
        return await handler(self._apply(request))
