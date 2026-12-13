"""
Composer configuration constants.

Central place for shared settings so any module can import them
without creating circular dependencies.
"""

# Prompt caching — caches the SYSTEM MESSAGE on the provider's servers (the tools
# block and conversation history are not cached by the OpenRouter/Claude path).
# Subsequent turns read the cached system prompt at reduced cost. Routed
# automatically per chat model (see create_composer_agent):
#   - ChatAnthropic          -> AnthropicPromptCachingMiddleware (cache_control)
#     (direct-Anthropic BYOK only)
#   - ChatBedrockConverse    -> BedrockPromptCachingMiddleware   (cachePoint)
#     (standalone Bedrock BYOK only)
#   - ChatOpenAI w/ anthropic/ slug -> OpenRouterClaudePromptCachingMiddleware
#     (OpenRouter Claude; per-block cache_control on system msg only)
# Toggle to False to disable, or change ttl to "1h" for longer cache.
PROMPT_CACHING_ENABLED = True
PROMPT_CACHING_TTL = "5m"  # "5m" or "1h"

# Context summarization — when the message history in a Composer session
# exceeds COMPACTION_TOKEN_THRESHOLD tokens, SummarizationMiddleware (wired in
# create_composer_agent) summarizes the older messages, keeping the most recent
# COMPACTION_PRESERVE_RECENT verbatim. Prevents quality degradation / context
# overflow in long sessions. (PR-3: replaced the legacy deterministic
# composer_compaction module.)
COMPACTION_ENABLED = True
COMPACTION_TOKEN_THRESHOLD = 80_000  # tokens before summarization triggers
COMPACTION_PRESERVE_RECENT = 6       # recent messages kept verbatim after summarization

# Consecutive failure threshold — after this many consecutive tool failures,
# a guidance event is published to alert the frontend and logs.
CONSECUTIVE_FAILURE_THRESHOLD = 3
