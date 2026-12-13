"""
Composer DeepAgent Configuration

Creates the workflow builder assistant agent using LangChain Agents.
"""
import logging
from typing import Any, List, Optional

from langchain.agents import create_agent
from langchain.agents.middleware import (
    SummarizationMiddleware,
    AgentMiddleware,
)
from langchain_anthropic.middleware.prompt_caching import AnthropicPromptCachingMiddleware

try:
    from langchain_aws import ChatBedrockConverse
except ImportError:
    ChatBedrockConverse = None

try:
    from langchain_aws.middleware.prompt_caching import (
        BedrockPromptCachingMiddleware,
    )
    _BEDROCK_CACHING_IMPORT_ERROR: Optional[str] = None
except ImportError as _e:
    BedrockPromptCachingMiddleware = None
    _BEDROCK_CACHING_IMPORT_ERROR = str(_e)


from .openrouter_prompt_caching import (
    OpenRouterClaudePromptCachingMiddleware,
    is_openrouter_anthropic_model,
)
from .composer_tools import create_composer_tools
from .composer_graph_tools import AUTHORING_TOOL_NAMES
from .tool_tiers import TierMiddleware
from .composer_prompts import (
    COMPOSER_SUMMARY_PROMPT,
    ASSISTANT_SYSTEM_PROMPT,
)
from .composer_graph_prompts import build_system_prompt
from .composer_config import (
    PROMPT_CACHING_ENABLED,
    PROMPT_CACHING_TTL,
    COMPACTION_ENABLED,
    COMPACTION_TOKEN_THRESHOLD,
    COMPACTION_PRESERVE_RECENT,
)

logger = logging.getLogger(__name__)


class SerialToolCallsMiddleware(AgentMiddleware):
    """Force ONE tool call per model step on providers that support it.

    Our HITL machinery is one-question-at-a-time: the executor captures a single
    pending interrupt (interrupt_tuple[0]) and resumes with a bare
    Command(resume=value). If the model emits TWO interrupt-firing tool calls in
    one super-step (e.g. two execute_integration_tool calls that both hit the
    approval gate), LangGraph ends up with multiple concurrent interrupts and the
    resume fails with "must specify the interrupt id". Disabling parallel tool
    calls makes the single-interrupt assumption hold.

    Applied only to ChatOpenAI (the OpenRouter and OpenAI),
    where `parallel_tool_calls` is reliably supported; other providers are left
    untouched (a blind kwarg would break their bind_tools).
    """

    def _apply(self, request: Any) -> None:
        try:
            from langchain_openai import ChatOpenAI
            if isinstance(request.model, ChatOpenAI):
                request.model_settings = {
                    **request.model_settings,
                    "parallel_tool_calls": False,
                }
        except Exception:  # pragma: no cover — never break the model call on this
            pass

    def wrap_model_call(self, request, handler):
        self._apply(request)
        return handler(request)

    async def awrap_model_call(self, request, handler):
        self._apply(request)
        return await handler(request)


# Keep in sync with hitl_tools (composer_tools.py) / function names in composer_hitl_tools.py.
# If a HITL tool is renamed, the filter silently stops withholding it (degrades to today's
# behavior — safe, only loses the saving).
_ASSISTANT_FIRST_STEP_WITHHELD_TOOLS = frozenset({
    "ask_user_choice", "ask_user_yes_no", "ask_user_free_text",
    "ask_user_multi_choice", "request_credential",
})


class FirstStepHITLWithholdMiddleware(AgentMiddleware):
    """Assistant-only: drop the 5 HITL tools on the FIRST model step of a turn.

    When the last message is a HumanMessage (= the first model call of this turn) we drop the
    5 HITL schemas; on any later step (last message is an AI/Tool message) the full set is
    exposed. A 1-step chit-chat turn pays zero HITL-tool tokens. Discovery + execute + knowledge
    tools stay on step 1 so the agent can always start acting; request_credential is never a
    valid first action anyway (it needs auth_options sourced from a prior discovery call).

    Precise contract: a structured ask_user_* question can only render from step 2 onward. A
    discovery/execute-shaped turn reaches step 2 naturally and asks there. A *single-step*
    clarify-first turn (no lookup needed) answers in prose this turn instead of opening with a
    structured widget — acceptable on a Q&A surface, and the tradeoff that buys the token
    saving. (The tools stay in the ToolNode, so a tool call the model emits from memory still
    executes; only the schema bound to the model is trimmed on step 1.)

    Gated to profile=='assistant' at registration; composer never gets it.
    """

    def _filter(self, request: Any) -> Any:
        from langchain_core.messages import HumanMessage
        msgs = getattr(request, "messages", None)
        if not msgs or not isinstance(msgs[-1], HumanMessage):
            return request  # later step -> expose the full toolset
        filtered = [
            t for t in request.tools
            if getattr(t, "name", None) not in _ASSISTANT_FIRST_STEP_WITHHELD_TOOLS
        ]
        if len(filtered) == len(request.tools):
            return request  # nothing to drop
        return request.override(tools=filtered)

    def wrap_model_call(self, request, handler):
        return handler(self._filter(request))

    async def awrap_model_call(self, request, handler):
        return await handler(self._filter(request))


def create_composer_agent(
    organization_id: str,
    user_id: str,
    workflow_id: Optional[str],
    db_session_maker: Any,
    composer_chat_id: Optional[str] = None,
    checkpointer: Optional[Any] = None,
    store: Optional[Any] = None,
    chat_model: Any = None,
    model: Optional[str] = None,
    max_iterations: int = 100,
    profile: str = "composer",
    tools: Optional[List] = None,
    system_prompt: Optional[str] = None,
) -> Any:
    """
    Create an agent configured for workflow composition.

    chat_model must be pre-initialized with the user's credentials via initialize_llm().

    Args:
        organization_id: Organization context
        user_id: User context
        workflow_id: Target workflow ID to edit
        db_session_maker: Async session factory
        checkpointer: LangGraph checkpointer
        store: LangGraph store (optional)
        chat_model: Pre-initialized chat model (required)
        model: Model string for logging
        max_iterations: Max agent loop iterations
        profile: Agent surface. "composer" (default) = the workflow builder:
            graph read/write tools behind a two-tier binding (TierMiddleware).
            "assistant" = the standard chat: NO workflow access, discovery /
            credential / HITL tools only. Both share this one factory so the
            assistant reuses HITL/resume/streaming/usage.

    Returns:
        Configured agent instance
    """
    if chat_model is None:
        raise ValueError(
            "chat_model is required. Use initialize_llm() "
            "to create it with user credentials."
        )

    # project_assistant is the assistant surface served to an organization's
    # EXTERNAL end-users: same slim middleware, but its toolset
    # is built by the caller (deny-by-default) rather than here.
    is_assistant = profile in ("assistant", "project_assistant")

    # Create tools with context. The assistant profile hard-excludes all
    # workflow-CRUD/run tools inside create_composer_tools.
    #
    # An explicit `tools` list overrides construction entirely. That is how the
    # Projects surface passes a deny-by-default toolset: the built-in assistant
    # profile hands out org-wide knowledge search and org-wide file reads, which
    # an external end-user must never reach.
    if tools is None:
        tools = create_composer_tools(
            organization_id=organization_id,
            user_id=user_id,
            workflow_id=workflow_id,
            db_session_maker=db_session_maker,
            composer_chat_id=composer_chat_id,
            profile=profile,
        )

    if system_prompt is not None:
        # Caller-supplied, and it wins. Same rationale as the `tools` override
        # above: the Projects surface serves a CUSTOMER's end-users, so neither
        # its toolset nor the prompt describing that toolset can be inherited
        # from the in-app assistant — that prompt names ModuleX and advertises
        # tools this surface deliberately withholds.
        pass
    elif is_assistant:
        # Standard chat: org-scoped, no workflow/focus language.
        system_prompt = ASSISTANT_SYSTEM_PROMPT.format(
            organization_id=organization_id,
        )
    else:
        # Assembled per tier: the authoring rules appear exactly when the authoring tools do.
        # A prompt describing a tool the agent does not currently hold is the same defect as a
        # prompt naming a tool that does not exist at all — v1 shipped three of those.
        #
        # include_author=False is the FIRST model step of every turn. TierMiddleware binds the
        # authoring tools once the agent calls enter_build_mode, and the prompt that describes
        # them is delivered the same way the tools are: on request, not on every call.
        system_prompt = build_system_prompt(
            organization_id=organization_id,
            workflow_id=workflow_id,
            include_hitl=True,
            include_author=True,
        )

    effective_model = model or "unknown"

    # Configure middleware
    # Serialize tool calls (ChatOpenAI) so the model can't fire two
    # interrupt-gated tools in one step — our HITL resume handles one interrupt
    # at a time. Applies to both profiles.
    middleware = [SerialToolCallsMiddleware()]

    # Assistant token lever: on the FIRST model step of a turn the 5 HITL tools are never the
    # correct first action, so withhold their schemas. Composer MUST NOT get this — gated here.
    if is_assistant:
        middleware.append(FirstStepHITLWithholdMiddleware())

    # Context summarization (PR-3) — replaces the legacy deterministic
    # composer_compaction.maybe_compact_checkpoint. When the conversation
    # exceeds COMPACTION_TOKEN_THRESHOLD, SummarizationMiddleware summarizes the
    # older messages (keeping the most recent COMPACTION_PRESERVE_RECENT
    # verbatim) INSIDE the agent loop — for both fresh and resume runs, no
    # manual checkpoint surgery. Added first so summarization runs before the
    # prompt-caching middleware caches the (now shorter) message set. Node and
    # credential IDs remain re-fetchable via get_current_workflow(); the summary
    # prompt also asks to preserve them verbatim as a safeguard.
    if COMPACTION_ENABLED:
        middleware.append(
            SummarizationMiddleware(
                model=chat_model,
                trigger=("tokens", COMPACTION_TOKEN_THRESHOLD),
                keep=("messages", COMPACTION_PRESERVE_RECENT),
                summary_prompt=COMPOSER_SUMMARY_PROMPT,
            )
        )
        logger.info(
            "Composer summarization enabled (trigger=%d tokens, keep=%d msgs)",
            COMPACTION_TOKEN_THRESHOLD,
            COMPACTION_PRESERVE_RECENT,
        )

    # Prompt caching — route to the provider-specific middleware based on the model
    # instance. Four routes (all wired below):
    #   - ChatAnthropic (direct-Anthropic BYOK) -> AnthropicPromptCachingMiddleware
    #   - ChatBedrockConverse (standalone Bedrock BYOK) -> BedrockPromptCachingMiddleware
    #   - ChatOpenAI w/ an `anthropic/` slug (OpenRouter Claude) ->
    #     OpenRouterClaudePromptCachingMiddleware. Caching IS applied here (explicit
    #     per-block cache_control on the SYSTEM MESSAGE ONLY, Bedrock-safe; the tools
    #     block is NOT yet cached).
    #   - any other ChatOpenAI (e.g. gpt-* via OpenRouter, or OpenAI BYOK) -> no caching
    #     middleware (relies on OpenAI's implicit server-side caching).
    if PROMPT_CACHING_ENABLED:
        from langchain_anthropic import ChatAnthropic
        is_bedrock = ChatBedrockConverse is not None and isinstance(
            chat_model, ChatBedrockConverse
        )
        if is_bedrock and BedrockPromptCachingMiddleware is not None:
            middleware.append(
                BedrockPromptCachingMiddleware(ttl=PROMPT_CACHING_TTL)
            )
            logger.info(
                "Composer prompt caching enabled: Bedrock (ttl=%s)",
                PROMPT_CACHING_TTL,
            )
        elif is_bedrock:
            logger.warning(
                "Composer prompt caching: Bedrock model detected but "
                "BedrockPromptCachingMiddleware unavailable: %s. "
                "Upgrade langchain-aws.",
                _BEDROCK_CACHING_IMPORT_ERROR,
            )
        elif isinstance(chat_model, ChatAnthropic):
            middleware.append(
                AnthropicPromptCachingMiddleware(ttl=PROMPT_CACHING_TTL)
            )
            logger.info(
                "Composer prompt caching enabled: Anthropic (ttl=%s)",
                PROMPT_CACHING_TTL,
            )
        elif is_openrouter_anthropic_model(chat_model):
            # Managed Claude via OpenRouter uses ChatOpenAI with an anthropic/ slug on
            # /chat/completions (so provider routing -> Bedrock works). Use EXPLICIT
            # per-block cache_control (Bedrock-safe), not the Anthropic middleware's
            # top-level cache_control (which OpenRouter restricts to Anthropic, excluding
            # Bedrock).
            middleware.append(
                OpenRouterClaudePromptCachingMiddleware(ttl=PROMPT_CACHING_TTL)
            )
            logger.info(
                "Composer prompt caching enabled: OpenRouter/Claude breakpoint (ttl=%s)",
                PROMPT_CACHING_TTL,
            )
        else:
            logger.info(
                "Composer prompt caching skipped: unsupported model type %s",
                type(chat_model).__name__,
            )

    # Composer-only: withhold the authoring tools until the agent asks to build.
    #
    # This replaces three middlewares that were removed rather than reconfigured:
    #   TodoListMiddleware   (894 tok)  — `write_todos` was bound on every call and the system
    #                                     prompt never mentioned it once, so the model paid for a
    #                                     planning tool it was never told about.
    #   FilesystemMiddleware (2,249)    — a scratch filesystem the workflow builder does not use,
    #                                     sitting alongside the org-file tools it is easy to
    #                                     confuse it with.
    #   SubAgentMiddleware   (1,667)    — its purpose was keeping catalog-discovery noise out of
    #                                     the builder's context, which the tier split does
    #                                     properly: the discovery tools ARE the inspect tier.
    #
    # Measured tier floors against the old 26,274: INSPECT 4,191 (-84%), AUTHOR 6,501 (-75%).
    if not is_assistant:
        middleware.append(TierMiddleware(AUTHORING_TOOL_NAMES))

    # Build agent kwargs (max_iterations is set via recursion_limit in config)
    agent_kwargs = {
        "model": chat_model,
        "tools": tools,
        "system_prompt": system_prompt,
        "middleware": middleware,
    }

    # Add optional components
    if checkpointer:
        agent_kwargs["checkpointer"] = checkpointer

    if store:
        agent_kwargs["store"] = store

    # Note: max_iterations is controlled via recursion_limit in invoke/stream config
    agent = create_agent(**agent_kwargs)

    logger.info(
        f"Created {profile} agent - "
        f"workflow: {workflow_id}, "
        f"org: {organization_id}, "
        f"model: {effective_model}, "
        f"max_iterations: {max_iterations}, "
        f"middleware: {[type(m).__name__ for m in middleware]}, "
        f"tools: {len(tools)}"
    )

    return agent


class ComposerSession:
    """
    Interactive composer session for workflow building.

    Maintains conversation state across multiple interactions.
    """

    def __init__(
        self,
        organization_id: str,
        user_id: str,
        workflow_id: str,
        db_session_maker: Any,
        chat_model: Any,
        checkpointer: Optional[Any] = None,
        model: Optional[str] = None,
    ):
        """
        Initialize a composer session.

        Args:
            organization_id: Organization context
            user_id: User context
            workflow_id: Target workflow ID
            db_session_maker: Async session factory
            chat_model: Pre-initialized chat model (required)
            checkpointer: LangGraph checkpointer
            model: Model string for logging
        """
        self.organization_id = organization_id
        self.user_id = user_id
        self.workflow_id = workflow_id
        self.db_session_maker = db_session_maker
        self.checkpointer = checkpointer
        self.model = model
        self.chat_model = chat_model
        self._agent = None
        self._thread_id = None

    @property
    def agent(self):
        """Lazy-load the agent."""
        if self._agent is None:
            self._agent = create_composer_agent(
                organization_id=self.organization_id,
                user_id=self.user_id,
                workflow_id=self.workflow_id,
                db_session_maker=self.db_session_maker,
                checkpointer=self.checkpointer,
                chat_model=self.chat_model,
                model=self.model,
            )
        return self._agent

    def set_thread_id(self, thread_id: str) -> None:
        """Set the thread ID for conversation persistence."""
        self._thread_id = thread_id

    async def chat(self, message: str) -> dict:
        """
        Send a message and get a response.

        Args:
            message: User message

        Returns:
            Response with agent's reply and any workflow changes
        """
        config = {}
        if self._thread_id:
            config = {"configurable": {"thread_id": self._thread_id}}

        result = await self.agent.ainvoke({
            "messages": [{"role": "user", "content": message}]
        }, config=config)

        messages = result.get("messages", [])
        if messages:
            last_message = messages[-1]
            if isinstance(last_message, dict):
                content = last_message.get("content", "")
            else:
                content = str(last_message)

            return {
                "response": content,
                "has_interrupt": "__interrupt__" in result,
                "full_result": result
            }

        return {
            "response": "No response from agent",
            "has_interrupt": False,
            "full_result": result
        }

    async def stream(self, message: str):
        """
        Stream agent execution events.

        Args:
            message: User message

        Yields:
            Event dictionaries from agent execution
        """
        config = {}
        if self._thread_id:
            config = {"configurable": {"thread_id": self._thread_id}}

        async for event in self.agent.astream_events(
            {"messages": [{"role": "user", "content": message}]},
            config=config,
            version="v2"
        ):
            yield event
