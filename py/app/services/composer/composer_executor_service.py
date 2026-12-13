"""
Composer Executor Service

Executes the composer DeepAgent in the background with event streaming.
"""
import copy
import logging
import asyncio
import json
from typing import Dict, Any, Optional, List
from datetime import datetime, timezone
import uuid

import openai
from langchain_core.exceptions import ContextOverflowError
from langchain_openai.chat_models.base import OpenAIRefusalError

from ..redis_event_service import get_redis_service
from ..checkpointer_service import get_checkpointer
from ...core.database import engine
from .composer_agent import create_composer_agent
from .composer_service import ComposerService

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 600  # 10 minutes

# Tools whose completion means the stored workflow changed, so the canvas must resync and the
# pending-changes flag must fire. Missing an entry here is the quietest failure in the system: the
# edit lands in the database, the composer reports success, and the user sees nothing appear —
# nothing raises and nothing logs, the canvas is simply never told.
#
# Module level rather than inside the run loop so a test can assert it, which is how the refactor
# that moved the write path to `apply_workflow_edit` was caught still listing the deleted tools.
WORKFLOW_MODIFYING_TOOLS = {
    "apply_workflow_edit",
    "patch_node_text",
    "set_workflow_input_parameters",
}


def _user_safe_error(exc: Exception) -> str:
    """Map an unexpected exception to a user-facing message that NEVER leaks
    framework internals (stack-ish text, doc URLs, class names).

    The full exception is still logged server-side with exc_info=True. Known
    actionable cases get a tailored message; everything else gets a generic one.
    """
    raw = str(exc)
    low = raw.lower()
    # Concurrent HITL interrupts (e.g. the model fired two approval-gated tools in
    # one step). Our HITL model is one-question-at-a-time; surface that plainly
    # instead of the raw LangGraph "specify the interrupt id ... Docs: <url>".
    if "multiple pending interrupts" in low or "interrupt id" in low:
        return (
            "I tried to do more than one thing that needs your confirmation at the "
            "same time. Please ask me to do one action at a time, then try again."
        )
    # Default: never echo the raw message (it can carry URLs / internals).
    return "Something went wrong while processing your request. Please try again."


def _classify_provider_error(exc: Exception) -> tuple[str, str]:
    """Map a generic-handler exception to (error_code, user_message). Detects
    OpenRouter->Bedrock transients so the FE can show a Retry affordance.

    The underlying openai.* exception type survives the bare re-raise from the
    in-stream handler and reaches the generic background handler, so isinstance
    classification here is reliable. Vocabulary stays in sync with B2's FE brief.
    """
    if isinstance(exc, openai.RateLimitError):
        return ("rate_limited",
                "The AI provider is busy right now. Please wait a moment and try again.")
    if isinstance(exc, openai.APITimeoutError):  # NOTE: subclass of APIConnectionError — check first
        return ("upstream_timeout",
                "The AI provider took too long to respond. Please try again.")
    if isinstance(exc, (openai.InternalServerError, openai.APIConnectionError)):
        return ("upstream_unavailable",
                "The AI provider is temporarily unavailable. Please try again in a moment.")
    low = str(exc).lower()
    if ("provider returned error" in low or "no instances available" in low
            or "overloaded" in low or "temporarily rate-limited" in low):
        return ("upstream_unavailable",
                "The AI provider is temporarily unavailable. Please try again in a moment.")
    return ("internal", _user_safe_error(exc))


async def execute_composer_in_background(
    composer_chat_id: str,
    workflow_id: Optional[str],
    message: Optional[str],
    run_id: str,
    organization_id: str,
    user_id: str,
    db_session_maker: Any,
    llm_config: Optional[Dict[str, Any]] = None,
    timeout: int = DEFAULT_TIMEOUT,
    resume_value: Optional[Dict[str, Any]] = None,
    profile: str = "composer",
) -> None:
    """
    Execute composer agent in background.

    Handles:
    - Agent invocation with message
    - Event publishing to Redis for SSE streaming
    - Database updates for chat messages
    - Error handling and cleanup

    Args:
        composer_chat_id: Composer chat UUID
        workflow_id: Target workflow UUID
        message: User message
        run_id: Execution run ID
        organization_id: Organization UUID
        user_id: User UUID
        db_session_maker: Async session factory
        timeout: Execution timeout in seconds

    Note:
        This function should be called via FastAPI's BackgroundTasks:
        ```python
        background_tasks.add_task(
            execute_composer_in_background,
            composer_chat_id=...,
            ...
        )
        ```
    """
    redis_service = await get_redis_service()

    try:
        await asyncio.wait_for(
            _execute_composer_core(
                composer_chat_id=composer_chat_id,
                workflow_id=workflow_id,
                message=message,
                run_id=run_id,
                organization_id=organization_id,
                user_id=user_id,
                db_session_maker=db_session_maker,
                llm_config=llm_config,
                resume_value=resume_value,
                profile=profile,
            ),
            timeout=timeout
        )

    except asyncio.TimeoutError:
        error_msg = f"Composer execution timed out after {timeout} seconds"
        logger.error(f"[COMPOSER {run_id}] {error_msg}")

        await redis_service.publish_event(run_id, {
            "type": "error",
            "message": error_msg,
            "error_code": "timeout"
        })

        # Settle persisted state BEFORE the terminal `done` event, mirroring the
        # success path: a getChat() triggered by `done` must observe 'failed', not
        # a zombie 'running' placeholder.
        await redis_service.set_status(
            run_id=run_id,
            status="failed",
            thread_id=composer_chat_id,
            organization_id=organization_id,
            error="Timeout"
        )
        await _mark_message_failed(db_session_maker, run_id, error_msg)

        async with db_session_maker() as db:
            await ComposerService.clear_running(
                uuid.UUID(composer_chat_id), db, expected_run_id=run_id
            )
            await db.commit()

        # Terminal done event LAST, after DB + Redis reflect the failure.
        await redis_service.publish_event(run_id, {
            "type": "done",
            "data": {
                "error": True,
                "error_message": error_msg,
                "error_code": "timeout",
                "response": "",
                "has_workflow_changes": False,
                "tool_calls": []
            }
        })

    except ContextOverflowError as e:
        # LLM provider rejected the request because the conversation
        # exceeded the model's context window. Composer's proactive
        # threshold (COMPACTION_TOKEN_THRESHOLD) is the first line of
        # defense; reaching here means the threshold was too generous
        # or compaction was disabled. Surface a user-actionable message
        # instead of the raw provider error.
        user_msg = (
            "Conversation history is too large for the current model. "
            "Start a new chat or ask a more focused question."
        )
        logger.warning(
            f"[COMPOSER {run_id}] Context overflow: {e}"
        )

        await redis_service.publish_event(run_id, {
            "type": "error",
            "message": user_msg,
            "error_code": "context_overflow"
        })
        # Settle persisted state BEFORE the terminal `done` (see Timeout handler).
        await redis_service.set_status(
            run_id=run_id,
            status="failed",
            thread_id=composer_chat_id,
            organization_id=organization_id,
            error="ContextOverflow"
        )
        await _mark_message_failed(db_session_maker, run_id, user_msg)
        async with db_session_maker() as db:
            await ComposerService.clear_running(
                uuid.UUID(composer_chat_id), db, expected_run_id=run_id
            )
            await db.commit()
        await redis_service.publish_event(run_id, {
            "type": "done",
            "data": {
                "error": True,
                "error_message": user_msg,
                "error_code": "context_overflow",
                "response": "",
                "has_workflow_changes": False,
                "tool_calls": []
            }
        })

    except OpenAIRefusalError as e:
        # OpenAI model declined to answer (safety policy refusal).
        # Distinct from a generic API error — the model produced a
        # well-formed refusal block. Surface the model's own wording
        # so the user understands the refusal came from the model.
        refusal_text = str(e) or "The model declined to respond."
        logger.info(
            f"[COMPOSER {run_id}] Model refusal: {refusal_text}"
        )

        await redis_service.publish_event(run_id, {
            "type": "error",
            "message": refusal_text,
            "error_code": "model_refusal"
        })
        # Settle persisted state BEFORE the terminal `done` (see Timeout handler).
        await redis_service.set_status(
            run_id=run_id,
            status="failed",
            thread_id=composer_chat_id,
            organization_id=organization_id,
            error="ModelRefusal"
        )
        await _mark_message_failed(db_session_maker, run_id, refusal_text)
        async with db_session_maker() as db:
            await ComposerService.clear_running(
                uuid.UUID(composer_chat_id), db, expected_run_id=run_id
            )
            await db.commit()
        await redis_service.publish_event(run_id, {
            "type": "done",
            "data": {
                "error": True,
                "error_message": refusal_text,
                "error_code": "model_refusal",
                "response": "",
                "has_workflow_changes": False,
                "tool_calls": []
            }
        })

    except asyncio.CancelledError:
        # User cancelled the run. `_execute_composer_core` already saved the
        # partial message (running_status="cancelled") and its `finally`
        # recorded the token usage consumed up to the stop point. The cancel
        # endpoint already published the live "cancelled" terminal + flipped
        # Redis status + cleared running_id for instant client feedback; we
        # re-assert the terminal state idempotently (cheap, covers any future
        # non-endpoint cancel path), then SWALLOW — this CancelledError is our
        # own control-flow sentinel (raised by the boundary check), not a
        # framework task cancellation, so ending the BackgroundTask cleanly is
        # correct. Mirrors execute_workflow_in_background's cancel handling.
        logger.info(f"[COMPOSER {run_id}] Execution cancelled by user")
        try:
            await redis_service.set_status(
                run_id=run_id,
                status="cancelled",
                thread_id=composer_chat_id,
                organization_id=organization_id,
            )
            async with db_session_maker() as db:
                await ComposerService.clear_running(
                    uuid.UUID(composer_chat_id), db, expected_run_id=run_id
                )
                await db.commit()
        except Exception as cleanup_err:
            logger.warning(
                f"[COMPOSER {run_id}] Cancel cleanup failed: {cleanup_err}"
            )

    except Exception as e:
        # Full detail to the server log; a sanitized message to the user/FE.
        logger.error(
            f"[COMPOSER {run_id}] Execution failed: {e}",
            exc_info=True
        )
        error_code, error_msg = _classify_provider_error(e)
        logger.info(f"[COMPOSER {run_id}] error_code={error_code}")

        await redis_service.publish_event(run_id, {
            "type": "error",
            "message": error_msg,
            "error_code": error_code
        })

        # Settle persisted state BEFORE the terminal `done` event, mirroring the
        # success path: a getChat() triggered by `done` must observe 'failed', not
        # a zombie 'running' placeholder.
        await redis_service.set_status(
            run_id=run_id,
            status="failed",
            thread_id=composer_chat_id,
            organization_id=organization_id,
            error=error_msg
        )
        await _mark_message_failed(db_session_maker, run_id, error_msg)

        async with db_session_maker() as db:
            await ComposerService.clear_running(
                uuid.UUID(composer_chat_id), db, expected_run_id=run_id
            )
            await db.commit()

        # Terminal done event LAST, after DB + Redis reflect the failure.
        await redis_service.publish_event(run_id, {
            "type": "done",
            "data": {
                "error": True,
                "error_message": error_msg,
                "error_code": error_code,
                "response": "",
                "has_workflow_changes": False,
                "tool_calls": []
            }
        })


async def _execute_composer_core(
    composer_chat_id: str,
    workflow_id: Optional[str],
    message: Optional[str],
    run_id: str,
    organization_id: str,
    user_id: str,
    db_session_maker: Any,
    llm_config: Optional[Dict[str, Any]] = None,
    resume_value: Optional[Dict[str, Any]] = None,
    profile: str = "composer",
) -> None:
    """Core composer execution logic.

    Two entry modes:
      - `message` set + `resume_value` None: fresh user turn (POST /chat).
        Adds the human message + AI placeholder, runs compaction if needed,
        invokes agent with `{"messages": [{"role":"user","content": message}]}`.
      - `resume_value` set + `message` None: resume after interrupt
        (POST /chat/{id}/resume). Adds only the new AI placeholder (no
        human turn — the user answered an interrupt, not asked a question),
        skips compaction (already done at original run start), invokes agent
        with `Command(resume=resume_value)`.

    Mutual-exclusion is asserted below. The same on_chain_stream
    `__interrupt__` handler covers chained interrupts during resume — a
    second interrupt during the resumed run writes a fresh audit row + sets
    a new Redis pending key + cold-exits (briefing §11.5.5 idempotency
    boundary: per-request_id state).

    Library grounding:
      - Skill `langgraph-persistence`: `Command(resume=value)` over the
        same `thread_id` rehydrates the agent from the checkpointer.
      - Skill `langgraph-human-in-the-loop`: `Command(resume=...)` is the
        only Command pattern intended as `astream*()` input.
    """
    if resume_value is None and message is None:
        raise ValueError(
            "_execute_composer_core: either `message` (fresh turn) or "
            "`resume_value` (interrupt resume) must be provided."
        )
    if resume_value is not None and message is not None:
        raise ValueError(
            "_execute_composer_core: `message` and `resume_value` are "
            "mutually exclusive — fresh-turn or resume, not both."
        )
    is_resume = resume_value is not None
    redis_service = await get_redis_service()

    # Set initial status
    await redis_service.set_status(
        run_id=run_id,
        status="running",
        thread_id=composer_chat_id,
        organization_id=organization_id,
        workflow_type="composer"
    )

    # Create AI message placeholder now (ensures different timestamp from
    # the human message that triggered this execution)
    async with db_session_maker() as db:
        await ComposerService.add_message(
            composer_chat_id=uuid.UUID(composer_chat_id),
            role="ai",
            content=[{"type": "metadata", "data": {"run_id": run_id}}],
            run_id=run_id,
            running_status="running",
            db=db
        )
        await db.commit()

    # Publish metadata
    await redis_service.publish_event(run_id, {
        "type": "metadata",
        "data": {
            "run_id": run_id,
            "thread_id": composer_chat_id,
            "workflow_id": workflow_id,
            "workflow_type": "composer",
            "timestamp": datetime.now(timezone.utc).isoformat()
        }
    })

    # Get checkpointer for conversation persistence
    checkpointer = await get_checkpointer(engine)

    # Resolve user's LLM via initialize_llm()
    # (same service as workflow execution / simple LLM chat)
    # Composer initializes TWO LLM instances: one for the main orchestrator
    # (higher max_tokens for complex multi-step JSON responses) and one for
    # SubAgentMiddleware's default_model (lower max_tokens, focused results).
    from ..workflow_engine import initialize_llm, extract_cache_tokens
    from ..llm_max_tokens_resolver import resolve_max_tokens
    from ...models.workflow_schemas import (
        LLMConfig as LLMConfigModel,
    )

    llm_config_model = LLMConfigModel(**llm_config)

    main_max_tokens = resolve_max_tokens(
        scenario="composer_main",
        integration_name=llm_config_model.integration_name,
        model_id=llm_config_model.model_id,
    )
    # Build a request_metadata bag so every Bedrock call made during this
    # composer session can be correlated in CloudWatch via `requestMetadata` filtering.
    # run_id is already a UUID unique to this composer session.
    # Non-Bedrock providers silently ignore this.
    base_request_metadata = {
        "app": "modulex",
        "surface": profile,
        "composer_run_id": str(run_id),
        "composer_chat_id": str(composer_chat_id),
        "workflow_id": str(workflow_id) if workflow_id else None,
        "organization_id": str(organization_id),
    }

    async with db_session_maker() as db:
        main_chat_model, credential_data = await initialize_llm(
            llm_config=llm_config_model,
            db=db,
            organization_id=organization_id,
            user_id=user_id,
            max_tokens=main_max_tokens,
            request_metadata={**base_request_metadata, "llm_role": "main"},
        )
    # initialize_llm may have rerouted a deprecated/maintenance model_id to its
    # replacement (effective served model). Sync it back onto the llm_config dict so
    # _record_composer_usage records the SERVED model (correct pricing/attribution).
    llm_config["model_id"] = llm_config_model.model_id

    model_string = (
        f"{llm_config['provider_id']}:"
        f"{llm_config['model_id']}"
    )
    logger.info(
        f"[COMPOSER {run_id}] Using model: {model_string} "
        f"(max_tokens={main_max_tokens})"
    )

    # One chat model. The composer used to build a SECOND client for SubAgentMiddleware —
    # credential resolution, a DB round-trip and a ChatOpenAI construction — and with the
    # subagents gone that was pure first-token latency for nothing.
    agent = create_composer_agent(
        organization_id=organization_id,
        user_id=user_id,
        workflow_id=workflow_id,
        db_session_maker=db_session_maker,
        composer_chat_id=composer_chat_id,
        checkpointer=checkpointer,
        chat_model=main_chat_model,
        model=model_string,
        profile=profile,
    )

    # Prepare config with thread_id for checkpointing and recursion limit
    config = {
        "configurable": {
            "thread_id": composer_chat_id
        },
        # Assistant is a shallow Q&A surface (<< 24 steps in practice); cap the
        # runaway-correction-loop blast radius (each step re-pays the uncached
        # 4-6K prefill). Composer keeps 100 for deep multi-step builds.
        # (was 50 — high limit allowed infinite correction loops)
        "recursion_limit": 24 if profile == "assistant" else 100,
    }

    # All tools that modify the workflow schema (type-specific tools call
    # apply_workflow_changes internally as a plain Python call, so LangGraph
    # never fires an on_tool_end for apply_workflow_changes in those cases.
    # We must track all of them here so canvas sync and pending-changes flag
    # are always set correctly.)

    # Track content chronologically
    thinking_data = None
    workflow_changes = None
    full_response_chunks = []  # For full response text
    content_blocks = []  # Chronological content blocks for DB
    pending_text = []  # Accumulate text before tool calls
    pending_tool_calls = {}  # tool_call_id -> block index

    # Accumulate token usage across all LLM calls
    # (main agent + subagents)
    total_input_tokens = 0
    total_output_tokens = 0
    # Prompt-cache breakdown of total_input_tokens (already inside it — never add these on top).
    total_cache_read_tokens = 0
    total_cache_write_tokens = 0
    # Record partial token counts and the final outcome even when a stream is cancelled.
    errored = False

    # Total LLM call counter — tracks how many LLM completions
    # have occurred in this execution.  Used for wind-down warnings.
    total_llm_calls = 0
    LLM_CALL_WARNING_THRESHOLD = 20

    # Consecutive failure tracking — when the agent fails multiple tool
    # calls in a row, publish a guidance event so the LLM (and user)
    # know something is wrong.
    from .composer_config import CONSECUTIVE_FAILURE_THRESHOLD
    consecutive_failures = 0

    def flush_pending_text():
        """Flush accumulated text to a content block."""
        nonlocal pending_text
        if pending_text:
            text = "".join(pending_text)
            content_blocks.append({
                "type": "text",
                "text": text
            })
            pending_text = []

    # Context compaction is now handled by SummarizationMiddleware inside the
    # agent loop (see create_composer_agent / PR-3), for both fresh and resume
    # runs — no manual pre-loop checkpoint surgery. The legacy
    # composer_compaction.maybe_compact_checkpoint was removed.

    # Build agent input: fresh user message OR Command(resume=...).
    # See langgraph-human-in-the-loop skill ("Command(resume) Warning"):
    # Command(resume=...) is the ONLY Command pattern intended as
    # astream*() input.
    if is_resume:
        from langgraph.types import Command
        agent_input: Any = Command(resume=resume_value)
        logger.info(
            f"[COMPOSER {run_id}] Resuming via Command(resume=...) on "
            f"thread_id={composer_chat_id}"
        )
    else:
        agent_input = {"messages": [{"role": "user", "content": message}]}

    try:
        # Stream agent execution
        async for event in agent.astream_events(
            agent_input,
            config=config,
            version="v2"
        ):
            event_kind = event.get("event")

            # Handle tool calls
            if event_kind == "on_tool_start":
                # Flush any pending text before tool call
                flush_pending_text()

                tool_name = event.get("name", "unknown")
                tool_input = event.get("data", {}).get("input", {})
                tool_call_id = event.get("run_id", str(uuid.uuid4()))
                timestamp = datetime.now(timezone.utc).isoformat()

                await redis_service.publish_event(run_id, {
                    "type": "tool_call",
                    "data": {
                        "tool": tool_name,
                        "input": _safe_serialize(tool_input),
                        "tool_call_id": tool_call_id,
                        "timestamp": timestamp
                    }
                })

                # Add tool_call block
                block_index = len(content_blocks)
                content_blocks.append({
                    "type": "tool_call",
                    "tool": tool_name,
                    "tool_call_id": tool_call_id,
                    "input": _safe_serialize(tool_input),
                    "timestamp": timestamp
                })
                pending_tool_calls[tool_call_id] = block_index

                # Track workflow changes for ALL modifying tools
                if tool_name in WORKFLOW_MODIFYING_TOOLS:
                    workflow_changes = {
                        "type": "pending",
                        "tool": tool_name,
                        "input": _safe_serialize(tool_input)
                    }

            # Handle tool results
            elif event_kind == "on_tool_end":
                tool_name = event.get("name", "unknown")
                tool_output = event.get("data", {}).get("output", {})
                tool_call_id = event.get("run_id")
                timestamp = datetime.now(timezone.utc).isoformat()

                # Parse and serialize the output
                parsed_result = _parse_tool_output(tool_output)
                serialized_output = _safe_serialize(tool_output)

                await redis_service.publish_event(run_id, {
                    "type": "tool_result",
                    "data": {
                        "tool": tool_name,
                        "tool_call_id": tool_call_id,
                        "output": serialized_output,
                        "timestamp": timestamp
                    }
                })

                # Add tool_result block
                content_blocks.append({
                    "type": "tool_result",
                    "tool": tool_name,
                    "tool_call_id": tool_call_id,
                    "output": parsed_result or serialized_output,
                    "timestamp": timestamp
                })

                # Remove from pending
                if tool_call_id in pending_tool_calls:
                    del pending_tool_calls[tool_call_id]

                # Track consecutive failures for guidance injection.
                # parsed_result can be dict, list, or None — only
                # dicts with success=False count as failures.
                tool_failed = (
                    isinstance(parsed_result, dict)
                    and (
                        parsed_result.get("success") is False
                        or (
                            "error" in parsed_result
                            and "success" not in parsed_result
                        )
                    )
                )
                if tool_failed:
                    consecutive_failures += 1
                    if consecutive_failures >= CONSECUTIVE_FAILURE_THRESHOLD:
                        error_msg = parsed_result.get(
                            "error", "Unknown error"
                        )
                        await redis_service.publish_event(run_id, {
                            "type": "guidance",
                            "data": {
                                "message": (
                                    f"Agent has failed "
                                    f"{consecutive_failures} "
                                    f"consecutive tool calls. "
                                    f"Last error: {error_msg}"
                                ),
                                "consecutive_failures":
                                    consecutive_failures
                            }
                        })
                        logger.warning(
                            f"[COMPOSER {run_id}] "
                            f"{consecutive_failures} consecutive "
                            f"tool failures — last: "
                            f"{tool_name}: {error_msg}"
                        )
                else:
                    consecutive_failures = 0

                # Handle workflow changes for ALL modifying tools
                if tool_name in WORKFLOW_MODIFYING_TOOLS:
                    if parsed_result and parsed_result.get("success"):
                        workflow_changes = {
                            "type": "applied",
                            "tool": tool_name,
                            "changes_made": parsed_result.get(
                                "changes_made", []
                            ),
                            "has_pending_changes": True
                        }

                        # Mark composer chat as having pending changes
                        async with db_session_maker() as db:
                            await ComposerService.set_pending_changes(
                                uuid.UUID(composer_chat_id),
                                True,
                                db
                            )
                            await db.commit()

                        await redis_service.publish_event(run_id, {
                            "type": "workflow_change",
                            "data": workflow_changes
                        })

                        # Emit workflow_sync for real-time canvas updates.
                        # The WS feedback loop (WS normalizing nodes and writing
                        # back to DB) is fixed in modulex-ws by removing
                        # normalizeWorkflowNodes from handleWorkflowExternalSync.
                        # Track B: only emit when focused — composer_tools
                        # already refuses workflow edits in unfocused chats,
                        # so workflow_id is expected to be set whenever a
                        # workflow_change tool result lands here.
                        if workflow_id:
                            await _emit_workflow_sync(
                                redis_service,
                                run_id,
                                workflow_id,
                                parsed_result,
                                db_session_maker
                            )

            # Handle tool errors
            elif event_kind == "on_tool_error":
                tool_name = event.get("name", "unknown")
                error_data = event.get("data", {})
                tool_call_id = event.get("run_id")
                timestamp = datetime.now(timezone.utc).isoformat()

                # Phase 0: `interrupt()` raises GraphInterrupt (a
                # GraphBubbleUp subclass). LangChain's astream_events
                # emits an on_tool_error for it BEFORE the LangGraph
                # runtime catches it and yields the `__interrupt__`
                # chunk on the values channel. We must NOT treat that
                # as a real tool failure — doing so converts the
                # interrupt into a `{success: False}` ToolMessage,
                # the LLM sees the payload as a tool error, the graph
                # never pauses, audit/Redis/SSE never persist. Skip
                # this event entirely; the `__interrupt__` chunk
                # handler below (event_kind == "on_chain_stream")
                # owns the pause-and-persist path.
                err_obj = error_data.get("error")
                from langgraph.errors import GraphBubbleUp
                if isinstance(err_obj, GraphBubbleUp):
                    logger.info(
                        "on_tool_error: ignoring GraphInterrupt for tool=%s "
                        "(handled by __interrupt__ chunk handler)",
                        tool_name,
                    )
                    continue

                # Extract error message
                error_msg = str(error_data.get("error", "Unknown error"))

                await redis_service.publish_event(run_id, {
                    "type": "tool_result",
                    "data": {
                        "tool": tool_name,
                        "tool_call_id": tool_call_id,
                        "output": {"error": error_msg, "success": False},
                        "timestamp": timestamp
                    }
                })

                # Add tool_result block with error
                content_blocks.append({
                    "type": "tool_result",
                    "tool": tool_name,
                    "tool_call_id": tool_call_id,
                    "output": {"error": error_msg, "success": False},
                    "timestamp": timestamp
                })

                # Remove from pending
                if tool_call_id in pending_tool_calls:
                    del pending_tool_calls[tool_call_id]

                # Track consecutive failures
                consecutive_failures += 1
                if consecutive_failures >= CONSECUTIVE_FAILURE_THRESHOLD:
                    await redis_service.publish_event(run_id, {
                        "type": "guidance",
                        "data": {
                            "message": (
                                f"Agent has failed {consecutive_failures} "
                                f"consecutive tool calls. Last error: {error_msg}"
                            ),
                            "consecutive_failures": consecutive_failures
                        }
                    })

                logger.warning(
                    f"[COMPOSER {run_id}] Tool {tool_name} failed: {error_msg}"
                )

            # Handle subagent delegation
            elif event_kind == "on_chain_start":
                metadata = event.get("metadata", {})
                if metadata.get("langgraph_node") == "task":
                    subagent_input = event.get("data", {}).get("input", {})
                    subagent_name = subagent_input.get("name", "unknown")
                    await redis_service.publish_event(run_id, {
                        "type": "subagent_start",
                        "data": {"subagent": subagent_name}
                    })

            # Handle LLM streaming
            elif event_kind == "on_chat_model_stream":
                chunk_data = event.get("data", {}).get("chunk", {})
                if hasattr(chunk_data, "content") and chunk_data.content:
                    content = chunk_data.content
                    chunk_text = _extract_text_from_content(content)

                    if chunk_text:
                        full_response_chunks.append(chunk_text)
                        pending_text.append(chunk_text)

                        await redis_service.publish_event(run_id, {
                            "type": "response_chunk",
                            "data": {"chunk": chunk_text}
                        })

            # Capture token usage from LLM completions
            elif event_kind == "on_chat_model_end":
                output = event.get("data", {}).get(
                    "output", None
                )
                if output and hasattr(output, "usage_metadata"):
                    usage = output.usage_metadata
                    if usage:
                        if isinstance(usage, dict):
                            total_input_tokens += (
                                usage.get("input_tokens", 0)
                                or usage.get("prompt_tokens", 0)
                                or 0
                            )
                            total_output_tokens += (
                                usage.get("output_tokens", 0)
                                or usage.get(
                                    "completion_tokens", 0
                                )
                                or 0
                            )
                        else:
                            total_input_tokens += (
                                getattr(
                                    usage, "input_tokens", 0
                                )
                                or 0
                            )
                            total_output_tokens += (
                                getattr(
                                    usage, "output_tokens", 0
                                )
                                or 0
                            )
                        # Prompt-cache breakdown, summed across the main agent AND every
                        # subagent call in this turn — the same scope as the totals above.
                        # Cache tokens are already included in total_input_tokens.
                        _cr, _cw = extract_cache_tokens(usage)
                        total_cache_read_tokens += _cr
                        total_cache_write_tokens += _cw

                # Track total LLM calls and warn if excessive
                total_llm_calls += 1
                if (
                    total_llm_calls >= LLM_CALL_WARNING_THRESHOLD
                    and total_llm_calls % LLM_CALL_WARNING_THRESHOLD == 0
                ):
                    logger.warning(
                        f"[COMPOSER {run_id}] Reached "
                        f"{total_llm_calls} LLM calls"
                    )
                    await redis_service.publish_event(
                        run_id, {
                            "type": "guidance",
                            "data": {
                                "message": (
                                    f"Session has made "
                                    f"{total_llm_calls} "
                                    f"LLM calls."
                                ),
                                "total_llm_calls":
                                    total_llm_calls,
                            }
                        }
                    )

            # Handle interrupts (human-in-the-loop) — Phase 0 reactivation.
            #
            # Detection is on `on_chain_stream` events (NOT `on_chain_end`).
            # Reason (verified against langgraph==1.2.0 source):
            #   - `pregel/_loop.py:1408-1419` emits INTERRUPT writes into
            #     stream_mode="updates" AND merges them into stream_mode="values"
            #     payloads at the same superstep.
            #   - `astream_events(version="v2")` internally calls
            #     `Pregel.astream(...)` with no `stream_mode`, defaulting to
            #     "values" (`langchain_core==1.4.0` `tracers/event_stream.py:1051-1057`).
            #   - Each values chunk surfaces as an `on_chain_stream` event whose
            #     `data.chunk` is the values payload (which contains `__interrupt__`).
            #   - `on_chain_end` for the top-level Pregel run receives
            #     `read_channels(...)` output (`_loop.py:1341` + `main.py:3465`),
            #     which deliberately excludes the INTERRUPT control-channel.
            #     That is why the pre-Phase-0 handler at this site (on
            #     `on_chain_end`) was dead code — kept intentionally as
            #     scaffolding during PR #34/#36 cleanup per briefing §2.7.
            # See langchain-stack-advisor consultation in the Phase 0 Task 6
            # implementation log + `langgraph-human-in-the-loop` skill
            # (composer wire-contract envelope, idempotency rules).
            elif event_kind == "on_chain_stream":
                chunk = event.get("data", {}).get("chunk")
                if isinstance(chunk, dict) and "__interrupt__" in chunk:
                    interrupt_tuple = chunk["__interrupt__"]
                    if not interrupt_tuple:
                        continue  # defensive — empty tuple should not happen
                    # langgraph emits a tuple of Interrupt objects (one per
                    # parallel branch that interrupted in this tick). Phase 0
                    # handles single-interrupt only; Phase 1+ may resume
                    # multiple via Command(resume={id: value, ...}).
                    first_interrupt = interrupt_tuple[0]
                    interrupt_value = getattr(
                        first_interrupt, "value", first_interrupt
                    )

                    from app.models.composer_events import (
                        ComposerUserInputRequestEvent,
                        parse_user_input_request,
                    )
                    from app.models.composer_interrupt_audit import (
                        ComposerInterruptAudit,
                    )
                    from pydantic import ValidationError

                    try:
                        # Composer envelope: {"type":"user_input_request","data":{...}}.
                        # Phase 1+ may also pass a bare UserInputRequest
                        # (no envelope); parse_user_input_request handles that.
                        if (
                            isinstance(interrupt_value, dict)
                            and interrupt_value.get("type")
                            == "user_input_request"
                        ):
                            envelope = (
                                ComposerUserInputRequestEvent.model_validate(
                                    interrupt_value
                                )
                            )
                            req = envelope.data
                        else:
                            req = parse_user_input_request(interrupt_value)
                        request_id = req.request_id
                        kind = req.kind
                        question_payload = req.model_dump(mode="json")
                    except ValidationError as validation_err:
                        logger.error(
                            f"[COMPOSER {run_id}] Interrupt payload failed "
                            f"schema validation: {validation_err}"
                        )
                        raise

                    # Write audit row (outcome=pending). The UNIQUE constraint
                    # on request_id makes this safe against duplicate detection
                    # — if the same request_id ever flows through twice we
                    # surface an IntegrityError rather than silently writing
                    # duplicates (langgraph-human-in-the-loop skill: idempotency
                    # rule for pre-interrupt side effects).
                    async with db_session_maker() as audit_db:
                        audit_row = ComposerInterruptAudit(
                            composer_chat_id=uuid.UUID(composer_chat_id),
                            run_id=run_id,
                            request_id=request_id,
                            triggered_by_user_id=uuid.UUID(user_id),
                            kind=kind,
                            question_payload=question_payload,
                            outcome="pending",
                        )
                        audit_db.add(audit_row)
                        await audit_db.commit()

                    # Publish typed user_input_request SSE event. Channel is
                    # resolved by redis_event_service._get_channel_name(run_id)
                    # to workflow:run:{run_id}:events (briefing §2.8).
                    await redis_service.publish_event(
                        run_id,
                        {
                            "type": "user_input_request",
                            "data": question_payload,
                        },
                    )

                    # Set Redis pending request key (3-layer resume-guard
                    # source of truth — briefing §11.5.17).
                    await redis_service.set_composer_pending_request(
                        chat_id=composer_chat_id,
                        request_id=request_id,
                        triggered_by_user_id=user_id,
                        kind=kind,
                    )

                    # Flip run status to interrupted.
                    await redis_service.set_status(
                        run_id=run_id,
                        status="interrupted",
                        thread_id=composer_chat_id,
                        organization_id=organization_id,
                    )

                    # Phase 0 follow-up: persist a `user_input_request` content
                    # block alongside the bare tool_call so chat-history
                    # scroll-back reconstructs the Q/A pair (FE renderer +
                    # types already wired — see FE integration brief §5.1).
                    # `answered: false` here; mark_audit_resumed flips it to
                    # true and appends the matching user_input_response block
                    # at resolve time. Same-message placement is intentional
                    # so the FE's back-reference lookup (in
                    # composer-message.tsx, request_id → request block) stays
                    # O(1) within one message rather than O(n) chat-wide.
                    content_blocks.append({
                        "type": "user_input_request",
                        "request": question_payload,
                        "answered": False,
                    })

                    # Persist partial AI message content + flip running_status.
                    flush_pending_text()
                    await _save_message_content(
                        db_session_maker,
                        run_id,
                        content_blocks,
                        thinking_data,
                        workflow_changes,
                        "interrupted",
                    )

                    # Append a HISTORY-ONLY `interrupted` terminal marker.
                    # The active client already received `user_input_request`
                    # (published live above) and must keep its SSE open to show
                    # the question — so we do NOT publish a live terminal. But a
                    # LATER reconnect replays this run's history; the marker lets
                    # subscribe_to_events stop the replay cleanly instead of
                    # falling through to a dead pub/sub channel and hanging.
                    await redis_service.append_history_event(
                        run_id,
                        {
                            "type": "interrupted",
                            "data": {"request_id": request_id, "kind": kind},
                        },
                    )

                    logger.info(
                        f"[COMPOSER {run_id}] Interrupt fired: "
                        f"request_id={request_id} kind={kind} — "
                        f"coroutine exiting, awaiting resume"
                    )
                    return  # Cold-storage exit; no parking, awaits Task 7 resume

            # Honor user-requested cancellation BETWEEN agent steps. Gated to the
            # two step-boundary events so we hit Redis ~once per LLM/tool call
            # (not once per streamed token). Crucially this runs AFTER the
            # on_chat_model_end branch above has accumulated that call's tokens,
            # so the `finally` block bills for every token consumed up to the
            # stop point — stopping early NEVER drops usage. The in-flight LLM
            # call completes (its tokens captured); all subsequent steps are
            # skipped. Mirrors the workflow executor's between-node cancel check
            # (workflow_executor_service.py).
            if (
                event_kind in ("on_chat_model_end", "on_tool_end")
                and await redis_service.is_cancelled(run_id)
            ):
                logger.info(
                    f"[COMPOSER {run_id}] Cancellation detected after "
                    f"{event_kind} — stopping agent (usage so far is recorded)"
                )
                raise asyncio.CancelledError(
                    "Composer run cancelled by user"
                )

    except asyncio.CancelledError:
        # This fires for BOTH a user stop AND a timeout: asyncio.wait_for in
        # execute_composer_in_background injects CancelledError INTO this
        # coroutine when DEFAULT_TIMEOUT elapses, which is indistinguishable
        # here from the boundary check's own raise. Disambiguate via the Redis
        # cancel flag (set ONLY by the cancel endpoints): only a genuine user
        # stop persists the partial message as 'cancelled'. On timeout we leave
        # the message untouched and re-raise so wait_for converts it to
        # TimeoutError and the outer timeout handler owns the 'failed' terminal
        # label — without this gate a timed-out run's message would say
        # 'cancelled' while Redis/SSE say 'failed' (state divergence).
        #
        # Either path RE-RAISES so:
        #   (1) the post-loop "completed" path is skipped (no false "done"),
        #   (2) the `finally` below still records the token usage accumulated
        #       up to the stop point (CancelledError is BaseException, so it
        #       does NOT hit `except Exception` and the finally still runs),
        #   (3) execute_composer_in_background finalizes the terminal state.
        # `errored` stays False — the LLM calls that were billed did succeed;
        # the run was cancelled, not failed.
        if await redis_service.is_cancelled(run_id):
            logger.info(
                f"[COMPOSER {run_id}] Run cancelled — saving partial content"
            )
            try:
                flush_pending_text()
                await _save_message_content(
                    db_session_maker,
                    run_id,
                    content_blocks,
                    thinking_data,
                    workflow_changes,
                    "cancelled",
                )
            except Exception as save_err:
                logger.warning(
                    f"[COMPOSER {run_id}] Failed to save partial content on "
                    f"cancel: {save_err}"
                )
        raise

    except Exception as e:
        errored = True
        logger.error(
            f"[COMPOSER {run_id}] Error during streaming: {e}",
            exc_info=True
        )

        # Save partial content before raising error
        # This ensures progress is not lost on recursion limit or other errors
        try:
            flush_pending_text()

            # Add a SANITIZED error block (this is what gets persisted + shown in
            # chat history — must not leak framework internals / doc URLs).
            content_blocks.append({
                "type": "error",
                "message": _user_safe_error(e),
                "timestamp": datetime.now(timezone.utc).isoformat()
            })

            await _save_message_content(
                db_session_maker,
                run_id,
                content_blocks,
                thinking_data,
                workflow_changes,
                "failed"
            )
            logger.info(
                f"[COMPOSER {run_id}] Saved "
                f"{len(content_blocks)} content blocks before error"
            )
        except Exception as save_err:
            logger.warning(
                f"[COMPOSER {run_id}] Failed to save partial content: "
                f"{save_err}"
            )

        raise

    finally:
        # Record usage REGARDLESS of how the stream ended — normal completion, error,
        # cancellation (asyncio.CancelledError doesn't hit `except Exception`), an
        # early `return`, or a client that stops the stream just before it finishes.
        # Each resumed run records only its own segment.
        if total_input_tokens or total_output_tokens:
            try:
                await _record_composer_usage(
                    db_session_maker=db_session_maker,
                    organization_id=organization_id,
                    user_id=user_id,
                    llm_config=llm_config,
                    credential_data=credential_data,
                    run_id=run_id,
                    success=not errored,
                    input_tokens=total_input_tokens,
                    output_tokens=total_output_tokens,
                    cache_read_tokens=total_cache_read_tokens,
                    cache_write_tokens=total_cache_write_tokens,
                    composer_chat_id=composer_chat_id,
                    workflow_id=workflow_id,
                )
            except Exception as usage_err:
                logger.warning(
                    f"[COMPOSER {run_id}] Failed to log usage: {usage_err}"
                )

    # Flush any remaining text
    flush_pending_text()

    # Execution completed successfully
    full_response = "".join(full_response_chunks)
    tool_count = sum(
        1 for b in content_blocks if b["type"] == "tool_call"
    )

    # Build done event data
    tool_calls_summary = _extract_tool_calls_summary(content_blocks)
    has_changes = (
        workflow_changes is not None and
        workflow_changes.get("type") == "applied"
    )
    done_data = {
        "response": full_response,
        "error_code": None,  # success — FE can always read done.data.error_code
        "has_workflow_changes": has_changes,
        "tool_calls": tool_calls_summary,
        "workflow_tool": (
            workflow_changes.get("tool") if workflow_changes else None
        ),
        "usage": {
            "input_tokens": total_input_tokens,
            "output_tokens": total_output_tokens,
            "total_tokens": (
                total_input_tokens + total_output_tokens
            ),
            "llm_calls": total_llm_calls,
        },
    }

    if workflow_changes and workflow_changes.get("type") == "applied":
        done_data["workflow_changes"] = workflow_changes

    # Save to database FIRST (before done event) so that the frontend's
    # getChat() call after receiving "done" finds all messages in the DB.
    await _save_message_content(
        db_session_maker,
        run_id,
        content_blocks,
        thinking_data,
        workflow_changes,
        "completed"
    )

    # Update status
    await redis_service.set_status(
        run_id=run_id,
        status="completed",
        thread_id=composer_chat_id,
        organization_id=organization_id
    )

    # Clear running state
    async with db_session_maker() as db:
        await ComposerService.clear_running(
            uuid.UUID(composer_chat_id), db, expected_run_id=run_id
        )
        await db.commit()

    # Publish done event AFTER DB writes complete, so the frontend's
    # getChat() reload will find all messages and correct state.
    await redis_service.publish_event(run_id, {
        "type": "done",
        "data": done_data
    })

    # Final sanitization: clean up any WS echo corruption in DB.
    # WS may have written root-level config duplicates via echo patches
    # during the composer run. This delayed write ensures the DB is clean.
    # Track B: skip when unfocused (workflow_id None) — composer should
    # not have produced workflow changes in that case; if it did, that's
    # a contract violation logged elsewhere.
    if has_changes and workflow_id:
        try:
            await asyncio.sleep(3)  # Wait for WS echo patches to flush
            await _final_sanitize_workflow(workflow_id, db_session_maker)
            logger.info(f"[COMPOSER {run_id}] Final sanitization completed")
        except Exception as e:
            logger.warning(f"[COMPOSER {run_id}] Final sanitization failed: {e}")
    elif has_changes and not workflow_id:
        logger.warning(
            "[COMPOSER %s] has_changes=True but workflow_id is None — "
            "unfocused chat should not produce workflow changes; "
            "skipping final sanitize",
            run_id,
        )

    logger.info(
        f"[COMPOSER {run_id}] Completed with {tool_count} tool calls"
    )


async def _final_sanitize_workflow(
    workflow_id: str,
    db_session_maker: Any,
) -> None:
    """
    Read the workflow from DB, strip root-level config duplicates, and write back.
    Called after composer completes to clean up any WS echo corruption.
    """
    from sqlalchemy import select
    from sqlalchemy.orm.attributes import flag_modified
    from ...models.workflow import Workflow
    from .composer_tools import _sanitize_node_configs

    async with db_session_maker() as db:
        stmt = select(Workflow).where(
            Workflow.id == uuid.UUID(workflow_id)
        ).with_for_update()
        result = await db.execute(stmt)
        workflow = result.scalar_one_or_none()

        if not workflow or not workflow.workflow_schema:
            return

        schema = copy.deepcopy(workflow.workflow_schema)
        _sanitize_node_configs(schema)

        # Also deduplicate nodes (WS echo may append duplicate nodes)
        seen_ids = set()
        deduped_nodes = []
        for node in schema.get("nodes", []):
            nid = node.get("id")
            if nid and nid not in seen_ids:
                seen_ids.add(nid)
                deduped_nodes.append(node)
        if len(deduped_nodes) != len(schema.get("nodes", [])):
            logger.info(
                f"Removed {len(schema.get('nodes', [])) - len(deduped_nodes)} "
                f"duplicate nodes from workflow {workflow_id}"
            )
            schema["nodes"] = deduped_nodes

        workflow.workflow_schema = schema
        flag_modified(workflow, "workflow_schema")
        await db.commit()


async def _emit_workflow_sync(
    redis_service: Any,
    run_id: str,
    workflow_id: str,
    parsed_output: Dict[str, Any],
    db_session_maker: Any
) -> None:
    """Emit workflow_sync event for real-time canvas updates."""
    try:
        async with db_session_maker() as db:
            from ...models.workflow import Workflow
            from sqlalchemy import select

            stmt = select(Workflow).where(
                Workflow.id == uuid.UUID(workflow_id)
            )
            result = await db.execute(stmt)
            workflow = result.scalar_one_or_none()

            if workflow and workflow.workflow_schema:
                schema = workflow.workflow_schema
                # Strip root-level config duplicates before sending
                from .composer_tools import _sanitize_node_configs
                clean_schema = copy.deepcopy(schema)
                _sanitize_node_configs(clean_schema)
                # Include the workflows.input column so live frontend
                # sessions can update the Start Node default-value bag
                # after composer-driven set_workflow_input_parameters
                # calls. Frontend / modulex-ws receivers may ignore this
                # field if not yet wired — it is forward-compatible.
                workflow_input = copy.deepcopy(workflow.input or {})
                await redis_service.publish_event(run_id, {
                    "type": "workflow_sync",
                    "data": {
                        "workflow_id": workflow_id,
                        "source": "composer",
                        "edit_version": parsed_output.get(
                            "edit_version", workflow.edit_version
                        ),
                        "changes_made": parsed_output.get(
                            "changes_made", []
                        ),
                        "workflow": {
                            "nodes": clean_schema.get("nodes", []),
                            "edges": clean_schema.get("edges", []),
                            "metadata": clean_schema.get("metadata", {}),
                            "state_schema": clean_schema.get(
                                "state_schema", {}
                            ),
                        },
                        "input": workflow_input,
                    }
                })
                logger.debug(
                    f"[COMPOSER {run_id}] Emitted workflow_sync event"
                )
    except Exception as sync_err:
        logger.warning(
            f"[COMPOSER {run_id}] Failed to emit workflow_sync: {sync_err}"
        )


def _extract_text_from_content(content: Any) -> str:
    """Extract text from various content formats."""
    if isinstance(content, str):
        return content
    elif isinstance(content, list):
        chunks = []
        for block in content:
            if isinstance(block, dict):
                if block.get("type") == "text":
                    chunks.append(block.get("text", ""))
                elif "text" in block:
                    chunks.append(block.get("text", ""))
            elif isinstance(block, str):
                chunks.append(block)
        return "".join(chunks)
    else:
        return str(content)


async def _mark_message_failed(
    db_session_maker: Any, run_id: str, error_message: str
) -> None:
    """Flip a zombie 'running' AI message to 'failed' + append a sanitized error block.

    No-op if the row is absent (failure before the placeholder commit) OR already
    terminal (the in-stream handler already saved 'failed'/'cancelled'/'interrupted').
    The 'running' gate makes this safe to call from every terminal handler without
    double-writing — an in-stream failure saved its own 'failed' message + error block,
    so this skips it; a pre-stream failure (checkpointer/initialize_llm/agent build)
    never ran the stream, so its placeholder is still 'running' and gets fixed here.
    """
    try:
        async with db_session_maker() as db:
            from sqlalchemy import select
            from ...models.composer_chat_message import ComposerChatMessage
            stmt = select(ComposerChatMessage).where(
                ComposerChatMessage.run_id == run_id
            )
            msg = (await db.execute(stmt)).scalar_one_or_none()
            if msg is None or msg.running_status != "running":
                return
            # REASSIGN (not .append) so SQLAlchemy flags the JSONB column dirty —
            # mirrors _save_message_content; in-place mutation is not tracked.
            msg.content = (msg.content or []) + [{
                "type": "error",
                "message": error_message,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }]
            msg.running_status = "failed"
            await db.commit()
    except Exception as mark_err:
        logger.warning(
            f"[COMPOSER {run_id}] Failed to mark zombie message failed: {mark_err}"
        )


async def _save_message_content(
    db_session_maker: Any,
    run_id: str,
    content_blocks: List[Dict[str, Any]],
    thinking_data: Optional[Dict[str, Any]],
    workflow_changes: Optional[Dict[str, Any]],
    status: str
) -> None:
    """Save message content to database."""
    async with db_session_maker() as db:
        from sqlalchemy import select
        from ...models.composer_chat_message import ComposerChatMessage

        stmt = select(ComposerChatMessage).where(
            ComposerChatMessage.run_id == run_id
        )
        result = await db.execute(stmt)
        msg = result.scalar_one_or_none()

        if msg:
            msg.content = content_blocks
            msg.thinking = thinking_data
            msg.workflow_changes = workflow_changes
            msg.running_status = status
            await db.commit()


def _extract_tool_calls_summary(
    content_blocks: List[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """Extract tool calls summary from content blocks for done event."""
    tool_calls = {}
    tool_results = {}

    for block in content_blocks:
        if block["type"] == "tool_call":
            tool_id = block.get("tool_call_id")
            tool_calls[tool_id] = {
                "tool": block["tool"],
                "input": block.get("input")
            }
        elif block["type"] == "tool_result":
            tool_id = block.get("tool_call_id")
            tool_results[tool_id] = block.get("output")

    # Combine calls with results
    summary = []
    for tool_id, call in tool_calls.items():
        summary.append({
            "tool": call["tool"],
            "input": call["input"],
            "output": tool_results.get(tool_id)
        })

    return summary


def _parse_tool_output(tool_output: Any) -> Optional[Dict[str, Any]]:
    """Parse tool output from various formats (ToolMessage, dict, etc.)."""
    if tool_output is None:
        return None

    # If it's already a dict with 'success', return as-is
    if isinstance(tool_output, dict) and "success" in tool_output:
        return tool_output

    # Try to get content from ToolMessage or similar object
    content = None
    if hasattr(tool_output, "content"):
        content = tool_output.content
    elif isinstance(tool_output, dict) and "content" in tool_output:
        content = tool_output["content"]

    if content is None:
        return None

    # Parse JSON string content
    if isinstance(content, str):
        try:
            return json.loads(content)
        except json.JSONDecodeError:
            return None

    # If content is already a dict
    if isinstance(content, dict):
        return content

    return None


def _safe_serialize(data: Any) -> Any:
    """Safely serialize data for JSON, handling non-serializable types."""
    if data is None:
        return None

    if isinstance(data, (str, int, float, bool)):
        return data

    if isinstance(data, dict):
        return {k: _safe_serialize(v) for k, v in data.items()}

    if isinstance(data, (list, tuple)):
        return [_safe_serialize(item) for item in data]

    if hasattr(data, "__dict__"):
        return _safe_serialize(data.__dict__)

    # Fallback to string representation
    return str(data)


async def _record_composer_usage(
    db_session_maker: Any,
    organization_id: str,
    user_id: str,
    llm_config: Dict[str, Any],
    credential_data: Dict[str, Any],
    run_id: str,
    success: bool = True,
    input_tokens: int = 0,
    output_tokens: int = 0,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
    composer_chat_id: Optional[str] = None,
    workflow_id: Optional[str] = None,
) -> None:
    """
    Record credential usage for composer execution.

    Uses the same record_llm_usage() service as workflow
    execution for consistent usage tracking.

    Token counts are accumulated from on_chat_model_end
    events during streaming (main agent + subagents).
    """
    from ..workflow_engine import record_llm_usage
    from ...models.workflow_schemas import (
        LLMConfig as LLMConfigModel,
    )

    llm_config_model = LLMConfigModel(**llm_config)

    credential_id = credential_data.get(
        "credential_id"
    )
    auth_type = credential_data.get("auth_type")

    async with db_session_maker() as db:
        await record_llm_usage(
            db=db,
            organization_id=organization_id,
            user_id=user_id,
            llm_config=llm_config_model,
            credential_id=credential_id,
            auth_type=auth_type,
            success=success,
            input_tokens=input_tokens or None,
            output_tokens=output_tokens or None,
            cache_read_tokens=cache_read_tokens or None,
            cache_write_tokens=cache_write_tokens or None,
            composer_chat_id=composer_chat_id,
            run_id=run_id,
            workflow_id=workflow_id,
        )

    _cached_pct = (
        (100.0 * (cache_read_tokens or 0) / input_tokens) if input_tokens else 0.0
    )
    logger.info(
        f"[COMPOSER {run_id}] Recorded usage for "
        f"{llm_config.get('integration_name')}/"
        f"{llm_config.get('model_id')} — "
        f"tokens: {input_tokens}in/{output_tokens}out "
        f"(cache read {cache_read_tokens}, write {cache_write_tokens}, "
        f"{_cached_pct:.1f}% of input served from cache)"
    )


async def execute_composer_resume(
    composer_chat_id: str,
    run_id: str,
    resume_value: Dict[str, Any],
    organization_id: str,
    user_id: str,
    db_session_maker: Any,
    llm_config: Dict[str, Any],
) -> None:
    """Resume a composer run via `Command(resume=resume_value)` (Phase 0).

    Thin wrapper around `execute_composer_in_background` that:
      - Looks up the workflow_id from the composer chat record (the user
        doesn't re-send it on /resume — it's inherent to the chat).
      - Forwards to the main entry point with `message=None` and
        `resume_value` set; `_execute_composer_core`'s resume branch then
        feeds `Command(resume=resume_value)` to the agent on the same
        thread_id, which rehydrates from the LangGraph checkpointer and
        returns the resume value out of the paused `interrupt()` call
        (langgraph-persistence skill).

    Refs MODULEX_COMPOSER_INTERRUPT_PLAN.md §6.3.
    """
    from sqlalchemy import select
    from ...models.composer_chat import ComposerChat

    # Look up workflow_id from the chat record. The chat row was created
    # by the original POST /chat call and persists across the interrupt.
    async with db_session_maker() as db:
        result = await db.execute(
            select(ComposerChat).where(
                ComposerChat.id == uuid.UUID(composer_chat_id)
            )
        )
        chat = result.scalar_one_or_none()
        if chat is None:
            raise ValueError(
                f"execute_composer_resume: composer chat not found "
                f"for id={composer_chat_id}"
            )
        workflow_id = str(chat.workflow_id) if chat.workflow_id else None
        # Derive the agent profile from the chat's surface so the resumed run
        # rebuilds the SAME agent (assistant must NOT regain workflow tools on
        # resume). This single point covers BOTH manual /resume and OAuth
        # auto-resume (api/credentials.py), since both funnel through here.
        profile = chat.kind or "composer"

    # Hand off to the main background entry point with resume_value set.
    # The same exception handlers (ContextOverflowError, OpenAIRefusalError,
    # broad Exception) wrap the resume path identically.
    await execute_composer_in_background(
        composer_chat_id=composer_chat_id,
        workflow_id=workflow_id,
        message=None,
        run_id=run_id,
        organization_id=organization_id,
        user_id=user_id,
        db_session_maker=db_session_maker,
        llm_config=llm_config,
        resume_value=resume_value,
        profile=profile,
    )
