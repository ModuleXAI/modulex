"""
Workflow Executor Service

Executes workflows in the background and publishes events to Redis.
"""
import logging
import asyncio
from dataclasses import dataclass
from typing import Dict, Any, Optional
from datetime import datetime, timezone

from sqlalchemy.ext.asyncio import AsyncSession
from langgraph.types import Command
from langchain_core.messages import BaseMessage, HumanMessage, AIMessage, SystemMessage

from .redis_event_service import get_redis_service
from .workflow_run_service import persist_run_start, persist_run_terminal
from .workflow_engine import WorkflowBuilder
from .workflow_execution_context import PlatformExecutionContext
from ..models.workflow_schemas import WorkflowDefinition, StateFieldType

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class WorkflowExecutionOutcome:
    """Terminal output from the shared workflow execution primitive."""

    status: str
    final_node: Optional[str] = None
    output: Any = None


def flatten_deployment_input(stored_input: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Unwrap a deployment's stored ``{"type", "value"}`` envelopes to runtime scalars.

    Workflow and deployment inputs are persisted nested — ``{"language": {"type":
    "string", "value": "Turkish"}}`` — but the engine writes state channels from
    flat values. The platform path flattens via ``normalize_workflow_input``
    before executing; the MCP gateway and Project runtime historically did not,
    so a parameter the caller OMITTED reached the workflow as the envelope dict
    instead of the scalar its published schema advertised (publication already
    flattens defaults, so the contract promised ``"Turkish"`` while execution
    delivered ``{"type": ..., "value": ...}``).

    Applied only to stored defaults, never to caller-supplied arguments: those
    are validated flat scalars already, and unwrapping them would corrupt a
    caller legitimately passing an object that happens to carry both keys.

    Idempotent — already-flat values pass through untouched.
    """
    if not isinstance(stored_input, dict):
        return {}
    return {
        key: value["value"]
        if isinstance(value, dict) and "value" in value and "type" in value
        else value
        for key, value in stored_input.items()
    }


def convert_dict_to_messages(messages_list: list) -> list:
    """
    Convert dict-format messages to LangChain Message objects.

    Handles:
    - {"role": "user", "content": "..."} -> HumanMessage
    - {"role": "assistant", "content": "..."} -> AIMessage
    - {"role": "system", "content": "..."} -> SystemMessage
    - Already BaseMessage objects -> pass through

    Args:
        messages_list: List of message dicts or BaseMessage objects

    Returns:
        List of BaseMessage objects
    """
    converted_messages = []

    for msg in messages_list:
        # Already a BaseMessage object
        if isinstance(msg, BaseMessage):
            converted_messages.append(msg)
            continue

        # Dict format - convert to BaseMessage
        if isinstance(msg, dict):
            role = msg.get("role", "user").lower()
            content = msg.get("content", "")

            if role == "user" or role == "human":
                converted_messages.append(HumanMessage(content=content))
            elif role == "assistant" or role == "ai":
                converted_messages.append(AIMessage(content=content))
            elif role == "system":
                converted_messages.append(SystemMessage(content=content))
            else:
                # Default to HumanMessage
                logger.warning(f"Unknown message role '{role}', defaulting to HumanMessage")
                converted_messages.append(HumanMessage(content=content))
        else:
            logger.warning(f"Unsupported message format: {type(msg)}, skipping")

    return converted_messages


def preprocess_input_messages(input_data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Preprocess input data to convert dict-format messages to BaseMessage objects.

    This ensures conversation history works correctly with LangGraph checkpointing.
    When thread_id is provided, LangGraph will:
    1. Load existing messages from checkpoint
    2. Append these new converted messages (via ADD reducer)
    3. Pass full conversation history to LLM node

    Args:
        input_data: Input dict potentially containing "messages" field

    Returns:
        Input dict with messages converted to BaseMessage objects
    """
    if "messages" in input_data and isinstance(input_data["messages"], list):
        input_data["messages"] = convert_dict_to_messages(input_data["messages"])

    return input_data


def serialize_messages(data: Any) -> Any:
    """
    Recursively serialize LangChain message objects to JSON-serializable dicts.

    Handles:
    - BaseMessage objects -> dict with type, content, etc.
    - Lists containing messages
    - Dicts containing messages
    - Other types pass through unchanged
    """
    if isinstance(data, BaseMessage):
        # Serialize LangChain message to dict
        message_dict = {
            "type": data.type,
            "content": data.content,
        }
        # Add additional fields if present
        if hasattr(data, 'additional_kwargs') and data.additional_kwargs:
            message_dict["additional_kwargs"] = data.additional_kwargs
        if hasattr(data, 'response_metadata') and data.response_metadata:
            message_dict["response_metadata"] = data.response_metadata
        if hasattr(data, 'id') and data.id:
            message_dict["id"] = data.id
        return message_dict
    elif isinstance(data, list):
        return [serialize_messages(item) for item in data]
    elif isinstance(data, dict):
        return {key: serialize_messages(value) for key, value in data.items()}
    else:
        return data

async def _perform_knowledge_retrieval(
    knowledge_config: Dict[str, Any],
    input_data: Dict[str, Any],
    organization_id: str,
    user_id: str,
    run_id: str,
    redis_service: Any,
    db_session_maker: Any,
    chat_id: Optional[str] = None,
    mcp_request_identity: Any = None,
) -> Optional[str]:
    """
    Perform knowledge retrieval for RAG and publish events.

    This function:
    1. Publishes node_started event
    2. Retrieves relevant knowledge from the configured knowledge base
    3. Publishes node_update event with results
    4. Saves events to chat_messages if chat_id provided
    5. Returns formatted context string

    Args:
        knowledge_config: Knowledge configuration dict
        input_data: Input data containing messages
        organization_id: Organization ID
        user_id: User ID (managed-retrieval usage attribution)
        run_id: Run ID for event publishing
        redis_service: Redis service for events
        db_session_maker: Database session maker
        chat_id: Optional chat ID for saving events to database

    Returns:
        Formatted context string or None if no results
    """
    import time
    from sqlalchemy import select
    from uuid import UUID as PyUUID
    from .knowledge import SearchService
    from ..models.credential import OrganizationIntegrationCredential
    from ..models.knowledge_base import KnowledgeBase
    from ..models.workflow_schemas import KnowledgeProviderType

    node_id = "knowledge_retrieval"
    node_name = "Knowledge Retrieval"
    start_time = time.time()

    # Extract user query from messages
    messages = input_data.get("messages", [])
    user_query = None

    for msg in reversed(messages):
        if isinstance(msg, dict):
            role = msg.get("role", "")
            content = msg.get("content", "")
        elif hasattr(msg, "type"):
            role = getattr(msg, "type", "")
            content = getattr(msg, "content", "") if hasattr(msg, "content") else ""
        else:
            continue

        if role in ["user", "human"]:
            user_query = content
            break

    if not user_query:
        logger.warning(f"[RUN {run_id}] No user message found for knowledge retrieval")
        return None

    # Get config values with defaults
    credential_id = knowledge_config.get("credential_id")
    provider_type = knowledge_config.get("provider_type", "modulexdb")
    top_k = knowledge_config.get("top_k", 5)
    min_score = knowledge_config.get("min_score", 0.3)
    max_tokens = knowledge_config.get("max_tokens", 2000)

    if not credential_id:
        logger.warning(f"[RUN {run_id}] No credential_id in knowledge_config")
        return None

    result = {
        "context": None,
        "matches_count": 0,
        "provider_type": provider_type,
        "knowledge_base_name": None,
        "error": None,
        "matches": []  # Match details for event
    }

    try:
        # Publish node_started event
        node_started_event = {
            "type": "node_started",
            "node": node_id,
            "name": node_name,
            "timestamp": start_time,
            "metadata": {
                "provider_type": provider_type,
                "query_preview": user_query[:100] + "..." if len(user_query) > 100 else user_query,
                "top_k": top_k,
                "min_score": min_score
            }
        }
        await redis_service.publish_event(run_id, node_started_event)

        # Save to chat_messages if chat_id provided
        if chat_id:
            await _append_event_to_chat(chat_id, run_id, node_started_event, db_session_maker)

        logger.info(f"[RUN {run_id}] [NODE_EVENT] node_started: {node_id}")

        # Convert IDs
        org_uuid = PyUUID(organization_id) if isinstance(organization_id, str) else organization_id
        cred_uuid = PyUUID(credential_id) if isinstance(credential_id, str) else credential_id

        async with db_session_maker() as db:
            # Get credential
            cred_result = await db.execute(
                select(OrganizationIntegrationCredential)
                .where(OrganizationIntegrationCredential.credential_id == cred_uuid)
                .where(OrganizationIntegrationCredential.organization_id == org_uuid)
            )
            credential = cred_result.scalar_one_or_none()

            if not credential:
                logger.warning(f"[RUN {run_id}] Knowledge credential not found: {credential_id}")
                result["error"] = "Credential not found"
                return None

            # Handle ModulexDB (native) provider
            if provider_type == "modulexdb" or provider_type == KnowledgeProviderType.MODULEXDB:
                kb_id = None
                kb_name = None

                if credential.metadata and isinstance(credential.metadata, dict):
                    kb_id = credential.metadata.get("knowledge_base_id")

                if not kb_id:
                    kb_result = await db.execute(
                        select(KnowledgeBase)
                        .where(KnowledgeBase.credential_id == credential.credential_id)
                        .where(KnowledgeBase.organization_id == org_uuid)
                    )
                    kb = kb_result.scalar_one_or_none()
                    if kb:
                        kb_id = str(kb.id)
                        kb_name = kb.name
                else:
                    kb_result = await db.execute(
                        select(KnowledgeBase)
                        .where(KnowledgeBase.id == PyUUID(kb_id))
                        .where(KnowledgeBase.organization_id == org_uuid)
                    )
                    kb = kb_result.scalar_one_or_none()
                    if kb:
                        kb_name = kb.name
                    else:
                        kb_id = None

                result["knowledge_base_name"] = kb_name

                if not kb_id:
                    logger.warning(f"[RUN {run_id}] No knowledge base linked to credential")
                    result["error"] = "No knowledge base linked"
                    return None

                # Query using SearchService
                search_service = SearchService(db)
                kb_uuid = PyUUID(kb_id) if isinstance(kb_id, str) else kb_id

                search_results = await search_service.search(
                    knowledge_base_id=kb_uuid,
                    organization_id=str(org_uuid),
                    query=user_query,
                    top_k=top_k,
                    min_score=min_score,
                    filters=None
                )
                matches = search_results.get("matches", [])
                result["matches_count"] = len(matches)

                if matches:
                    # Format context and collect match details
                    context_parts = []
                    match_details = []
                    estimated_tokens = 0

                    for i, match in enumerate(matches):
                        content = match.get("content", "")
                        score = match.get("score", 0)
                        chunk_tokens = len(content) // 4

                        if estimated_tokens + chunk_tokens > max_tokens:
                            break

                        metadata = match.get("metadata", {})
                        source = (
                            match.get("document_filename") or
                            metadata.get("filename") or
                            metadata.get("source") or
                            "Unknown"
                        )

                        chunk_text = f"[{i + 1}] (Source: {source}, Score: {score:.2f})\n{content}"
                        context_parts.append(chunk_text)
                        estimated_tokens += chunk_tokens

                        # Collect match details for event (short preview)
                        content_preview = content[:150].replace("\n", " ").strip()
                        if len(content) > 150:
                            content_preview += "..."

                        match_details.append({
                            "rank": i + 1,
                            "source": source,
                            "score": round(score, 3),
                            "preview": content_preview,
                            "chunk_id": match.get("chunk_id"),
                            "document_id": match.get("document_id")
                        })

                    result["context"] = "\n\n".join(context_parts)
                    result["matches"] = match_details

                    logger.info(
                        f"[RUN {run_id}] Knowledge retrieval successful - "
                        f"matches: {len(matches)}, context_length: {len(result['context'])}"
                    )
            else:
                # Only native ModuleX knowledge bases run through the knowledge path;
                # external vector databases are regular integrations.
                logger.warning(f"[RUN {run_id}] Unsupported knowledge provider type: {provider_type}")
                result["error"] = f"Unsupported knowledge provider type: {provider_type}"

    except Exception as e:
        logger.error(f"[RUN {run_id}] Knowledge retrieval failed: {e}", exc_info=True)
        result["error"] = str(e)
        if mcp_request_identity is not None:
            raise

    finally:
        # Publish node_update event
        end_time = time.time()
        duration_ms = (end_time - start_time) * 1000

        # Build matches summary for event
        matches_summary = result.get("matches", [])
        top_score = matches_summary[0]["score"] if matches_summary else None
        sources = list(set(m["source"] for m in matches_summary)) if matches_summary else []

        node_update_event = {
            "type": "node_update",
            "node": node_id,
            "name": node_name,
            "timestamp": end_time,
            "output": {
                "matches_count": result["matches_count"],
                "provider_type": result["provider_type"],
                "knowledge_base_name": result["knowledge_base_name"],
                "context_length": len(result["context"]) if result["context"] else 0,
                "has_results": result["context"] is not None,
                "top_score": top_score,
                "sources": sources,
                "matches": matches_summary,  # Detailed match info
                "error": result["error"],
                "duration_ms": round(duration_ms, 2)
            }
        }
        await redis_service.publish_event(run_id, node_update_event)

        # Save to chat_messages if chat_id provided
        if chat_id:
            await _append_event_to_chat(chat_id, run_id, node_update_event, db_session_maker)

        logger.info(f"[RUN {run_id}] [NODE_EVENT] node_update: {node_id} (duration: {duration_ms:.2f}ms)")

    return result.get("context")


# Default timeout for workflow execution (in seconds)
# 60 minutes = 3600 seconds
DEFAULT_WORKFLOW_TIMEOUT = 3600


async def execute_workflow_awaitable(
    *,
    workflow_def: WorkflowDefinition,
    input_data: Dict[str, Any],
    config: Dict[str, Any],
    run_id: str,
    thread_id: str,
    workflow_id: Any,
    deployment_id: Any,
    db_session_maker: Any,
    execution_context: Any,
    timeout: int,
    trigger_node_id: Optional[str] = None,
) -> WorkflowExecutionOutcome:
    """Run a published workflow to completion for an authenticated external call.

    The HTTP adapter cannot supply tenant, actor, deployment, or payer values:
    they are derived from the immutable execution context and the control-plane
    resolution performed by the caller (the MCP gateway, or the Projects
    runtime).

    Two context shapes are accepted. A context that supplies its own
    ``request_identity()`` / ``trigger_source`` / ``execution_subject_id``
    (Projects) is used as-is; anything else is treated as an MCP execution
    context, which is the original behaviour.
    """
    build_request_identity = getattr(execution_context, "request_identity", None)
    if callable(build_request_identity):
        request_identity = build_request_identity()
        trigger_type = execution_context.trigger_source
        execution_subject_id = execution_context.execution_subject_id
    else:
        from .mcp.identity import McpServiceIdentity

        request_identity = McpServiceIdentity.from_context(execution_context)
        trigger_type = "mcp"
        execution_subject_id = execution_context.service_principal_id

    # An in-app run has no MCP or project identity to attribute to: the organization pays and the
    # person or key that started it belongs in the ordinary columns. Its context says so by
    # returning None here, and the attribution columns come from the context itself instead.
    attribution = (
        request_identity.persistence_values()
        if request_identity is not None
        else {
            "user_id": getattr(execution_context, "user_id", None),
            "api_key_id": getattr(execution_context, "api_key_id", None),
        }
    )

    organization_id = str(execution_context.organization_id)
    await persist_run_start(
        db_session_maker,
        run_id=run_id,
        organization_id=organization_id,
        trigger_type=trigger_type,
        is_ad_hoc=False,
        workflow_id=workflow_id,
        thread_id=thread_id,
        deployment_id=deployment_id,
        input_snapshot=input_data,
        trigger_node_id=trigger_node_id,
        strict=True,
        **attribution,
    )

    try:
        return await asyncio.wait_for(
            _execute_workflow_core(
                workflow_def=workflow_def,
                input_data=input_data,
                config=config,
                run_id=run_id,
                thread_id=thread_id,
                organization_id=organization_id,
                # An execution subject for org credential resolution, never a
                # human usage or file-author identity: the MCP service
                # principal, or the project endpoint.
                user_id=str(execution_subject_id),
                db_session_maker=db_session_maker,
                mcp_request_identity=request_identity,
                execution_context=execution_context,
                raise_on_error=True,
                strict_persistence=True,
            ),
            timeout=timeout,
        )
    except TimeoutError:
        await persist_run_terminal(
            db_session_maker,
            run_id=run_id,
            organization_id=organization_id,
            status="failed",
            error="Workflow execution timed out",
            strict=True,
        )
        raise
    except asyncio.CancelledError:
        await asyncio.shield(
            persist_run_terminal(
                db_session_maker,
                run_id=run_id,
                organization_id=organization_id,
                status="cancelled",
                strict=True,
            )
        )
        raise
    except Exception as exc:
        await persist_run_terminal(
            db_session_maker,
            run_id=run_id,
            organization_id=organization_id,
            status="failed",
            error=str(exc)[:1000],
            strict=True,
        )
        raise


async def execute_workflow_in_background(
    workflow_def: WorkflowDefinition,
    input_data: Dict[str, Any],
    config: Dict[str, Any],
    run_id: str,
    thread_id: str,
    organization_id: str,
    user_id: str,
    db_session_maker: Any,  # AsyncSession maker
    timeout: int = DEFAULT_WORKFLOW_TIMEOUT,
    enable_token_streaming: bool = False,
    batch_interval_ms: int = 500,
    chat_id: str = None,
    knowledge_config: Optional[Dict[str, Any]] = None,
    trigger_type: str = "manual",
    is_ad_hoc: bool = False,
    workflow_id: Optional[str] = None,
    api_key_id: Optional[str] = None,
    schedule_id: Optional[str] = None,
    composer_chat_id: Optional[str] = None,
    deployment_id: Optional[str] = None,
    trigger_node_id: Optional[str] = None,
) -> None:
    """
    Execute workflow in background with timeout and cancellation support.

    This is a wrapper function that handles:
    - Timeout protection (default 60 minutes)
    - Cancellation checking
    - Error handling and cleanup

    Args:
        workflow_def: Workflow definition
        input_data: Initial input data
        config: Execution config
        run_id: Unique run ID
        thread_id: Thread ID
        organization_id: Organization ID
        user_id: User ID
        db_session_maker: Database session maker
        timeout: Maximum execution time in seconds (default: 3600 = 60 minutes)
        enable_token_streaming: Enable token-level streaming (only for simple LLM mode)
        batch_interval_ms: Batch interval for streaming in milliseconds (default: 500ms)
    """
    redis_service = await get_redis_service()

    # Durable run record (best-effort): START → running.
    # Powers Track C #workflow_run resolution + per-workflow/org run-history.
    await persist_run_start(
        db_session_maker,
        run_id=run_id,
        organization_id=organization_id,
        trigger_type=trigger_type,
        is_ad_hoc=is_ad_hoc,
        workflow_id=workflow_id,
        user_id=user_id,
        api_key_id=api_key_id,
        schedule_id=schedule_id,
        composer_chat_id=composer_chat_id,
        thread_id=thread_id,
        chat_id=chat_id,
        deployment_id=deployment_id,
        input_snapshot=input_data,
        trigger_node_id=trigger_node_id,
    )

    try:
        # Execute with timeout
        await asyncio.wait_for(
            _execute_workflow_core(
                workflow_def=workflow_def,
                input_data=input_data,
                config=config,
                run_id=run_id,
                thread_id=thread_id,
                organization_id=organization_id,
                user_id=user_id,
                db_session_maker=db_session_maker,
                enable_token_streaming=enable_token_streaming,
                batch_interval_ms=batch_interval_ms,
                chat_id=chat_id,
                knowledge_config=knowledge_config,
                # Built here rather than passed in, because this path's callers have never had one
                # to pass — they hand down organization and user as loose arguments. Without it a
                # sub-workflow node refuses on every in-app run, which is every run that is not an
                # MCP invocation or a project call.
                execution_context=PlatformExecutionContext(
                    organization_id=organization_id,
                    user_id=user_id,
                    api_key_id=api_key_id,
                    trigger_source=trigger_type,
                ),
            ),
            timeout=timeout
        )

    except asyncio.TimeoutError:
        logger.error(f"[RUN {run_id}] Workflow execution timed out after {timeout} seconds")

        # Publish timeout event
        timeout_event = {
            "type": "error",
            "message": f"Workflow execution timed out after {timeout} seconds",
            "error_type": "timeout"
        }
        await redis_service.publish_event(run_id, timeout_event)

        # Append timeout event to chat if chat_id exists
        if chat_id:
            await _append_event_to_chat(chat_id, run_id, timeout_event, db_session_maker)

        # Update status
        await redis_service.set_status(
            run_id=run_id,
            status="failed",
            thread_id=thread_id,
            organization_id=organization_id,
            error=f"Timeout after {timeout} seconds"
        )
        await persist_run_terminal(
            db_session_maker, run_id=run_id, organization_id=organization_id,
            status="failed", error=f"Timeout after {timeout} seconds",
        )

    except asyncio.CancelledError:
        logger.info(f"[RUN {run_id}] Workflow execution was cancelled")

        # Publish cancelled event
        cancel_info = await redis_service.get_cancel_info(run_id)
        cancelled_event = {
            "type": "cancelled",
            "data": cancel_info
        }
        await redis_service.publish_event(run_id, cancelled_event)

        # Append cancelled event to chat if chat_id exists
        if chat_id:
            await _append_event_to_chat(chat_id, run_id, cancelled_event, db_session_maker)

        # Update status
        await redis_service.set_status(
            run_id=run_id,
            status="cancelled",
            thread_id=thread_id,
            organization_id=organization_id
        )
        await persist_run_terminal(
            db_session_maker, run_id=run_id, organization_id=organization_id,
            status="cancelled",
        )

    except Exception as e:
        logger.error(f"[RUN {run_id}] Workflow execution failed: {e}", exc_info=True)

        # Publish error event
        await redis_service.publish_event(run_id, {
            "type": "error",
            "message": f"Execution failed: {str(e)}"
        })

        # Update status
        await redis_service.set_status(
            run_id=run_id,
            status="failed",
            thread_id=thread_id,
            organization_id=organization_id,
            error=str(e)
        )
        await persist_run_terminal(
            db_session_maker, run_id=run_id, organization_id=organization_id,
            status="failed", error=str(e),
        )

        # Update chat if in LLM mode
        if chat_id:
            await _update_chat_on_error(chat_id, run_id, str(e), db_session_maker)


async def _execute_workflow_core(
    workflow_def: WorkflowDefinition,
    input_data: Dict[str, Any],
    config: Dict[str, Any],
    run_id: str,
    thread_id: str,
    organization_id: str,
    user_id: str,
    db_session_maker: Any,
    enable_token_streaming: bool = False,
    batch_interval_ms: int = 500,
    chat_id: str = None,
    knowledge_config: Optional[Dict[str, Any]] = None,
    mcp_request_identity: Any = None,
    execution_context: Any = None,
    raise_on_error: bool = False,
    strict_persistence: bool = False,
) -> WorkflowExecutionOutcome:
    """
    Core workflow execution logic with cancellation support.

    This function performs the actual workflow execution and checks for
    cancellation requests between node executions.

    Args:
        enable_token_streaming: Enable token-level streaming (only for simple LLM mode)
        batch_interval_ms: Batch interval for streaming in milliseconds (default: 500ms)
    """
    redis_service = await get_redis_service()

    try:
        # Set initial status
        await redis_service.set_status(
            run_id=run_id,
            status="running",
            thread_id=thread_id,
            organization_id=organization_id,
            workflow_name=workflow_def.metadata.name,
            workflow_version=workflow_def.metadata.version,
            workflow_type="llm" if enable_token_streaming else "workflow"
        )

        # Publish metadata event
        metadata_event = {
            "type": "metadata",
            "data": {
                "run_id": run_id,
                "thread_id": thread_id,
                "workflow_name": workflow_def.metadata.name,
                "workflow_version": workflow_def.metadata.version,
                "workflow_type": "llm" if enable_token_streaming else "workflow",
                "timestamp": datetime.now(timezone.utc).isoformat()
            }
        }
        await redis_service.publish_event(run_id, metadata_event)

        # Append metadata to chat if chat_id exists
        if chat_id:
            await _append_event_to_chat(chat_id, run_id, metadata_event, db_session_maker)

        # ===== Knowledge Retrieval for RAG (LLM mode only) =====
        # Perform knowledge retrieval AFTER metadata event but BEFORE workflow execution
        if knowledge_config and enable_token_streaming:
            rag_context = await _perform_knowledge_retrieval(
                knowledge_config=knowledge_config,
                input_data=input_data,
                organization_id=organization_id,
                user_id=user_id,
                run_id=run_id,
                redis_service=redis_service,
                db_session_maker=db_session_maker,
                chat_id=chat_id,
                mcp_request_identity=mcp_request_identity,
            )

            # If we got RAG context, inject it as a system message
            if rag_context:
                rag_system_message = SystemMessage(content=(
                    "You are a helpful assistant with access to a knowledge base. "
                    "Use the following retrieved information to answer the user's question. "
                    "If the information doesn't contain the answer, say so clearly.\n\n"
                    "## Retrieved Knowledge:\n\n"
                    f"{rag_context}\n\n"
                    "---\n"
                    "Answer the user's question based on the above information."
                ))

                # Inject RAG system message at the beginning of messages
                if "messages" in input_data:
                    if isinstance(input_data["messages"], list):
                        input_data["messages"] = [rag_system_message] + input_data["messages"]
                    else:
                        input_data["messages"] = [rag_system_message, input_data["messages"]]
                else:
                    input_data["messages"] = [rag_system_message]

                logger.info(f"[RUN {run_id}] RAG context injected into messages")

        # Derive scenario_override for max_tokens resolution.
        # - LLM mode + knowledge_config  -> chat_with_knowledge
        # - LLM mode without knowledge   -> simple_chat
        # - Otherwise                    -> None (per-node type: workflow_llm_node / workflow_agent_node)
        if enable_token_streaming:
            scenario_override = (
                "chat_with_knowledge" if knowledge_config else "simple_chat"
            )
        else:
            scenario_override = None

        # Create new DB session for background task
        async with db_session_maker() as db:
            # Build workflow with streaming support (only for simple LLM mode)
            # Pass db_session_maker for parallel node execution (each node creates its own session)
            builder = WorkflowBuilder(
                db=db,
                organization_id=organization_id,
                user_id=user_id,
                run_id=run_id,  # For token streaming events
                redis_service=redis_service,  # For publishing streaming events
                enable_token_streaming=enable_token_streaming,  # ⭐ Only True for LLM mode
                batch_interval_ms=batch_interval_ms,  # ⭐ Batch interval for chunk streaming
                db_session_maker=db_session_maker,  # ⭐ For parallel node DB isolation
                scenario_override=scenario_override,
                mcp_request_identity=mcp_request_identity,
            )
            # Propagate the parent identity and run to child workflows.
            builder.execution_context = execution_context

            graph = await builder.build_workflow(workflow_def)

            # ⭐ Preprocess input: Convert dict messages to BaseMessage objects
            # This ensures conversation history works correctly when thread_id is provided
            processed_input = preprocess_input_messages(input_data.copy())

            # ⭐ Apply state schema defaults - ensure all fields have values
            # Defaults are applied first, then user input overrides them
            state_defaults = {}
            for field_name, field_def in workflow_def.state_schema.fields.items():
                if field_def.default is not None:
                    state_defaults[field_name] = field_def.default
                elif field_name not in processed_input:
                    # Apply type-appropriate empty defaults for fields without explicit defaults
                    type_defaults = {
                        StateFieldType.STRING: "",
                        StateFieldType.INTEGER: 0,
                        StateFieldType.FLOAT: 0.0,
                        StateFieldType.BOOLEAN: False,
                        StateFieldType.OBJECT: {},
                        StateFieldType.ARRAY: [],
                        StateFieldType.MESSAGES: [],
                    }
                    state_defaults[field_name] = type_defaults.get(field_def.type, None)

            # Merge: defaults first, then processed_input overrides
            final_input = {**state_defaults, **processed_input}

            logger.debug(f"[RUN {run_id}] State defaults applied: {list(state_defaults.keys())}")
            logger.debug(f"[RUN {run_id}] Final input keys: {list(final_input.keys())}")

            # Execute workflow and stream events
            # Note: node_started/node_retry/node_error events are published
            # directly to Redis from workflow_engine wrapper, not through stream
            last_node_name = None       # captured for the durable output_summary
            last_node_output = None
            async for chunk in graph.astream(
                final_input,
                config=config,
                stream_mode="updates"
            ):
                # Handle node updates
                if isinstance(chunk, dict):
                    for node_name, node_output in chunk.items():
                        if node_name not in ["__start__", "__end__"]:
                            # Handle interrupt events
                            if node_name == "__interrupt__":
                                # Initialize interrupt data with thread_id
                                interrupt_data = {
                                    "thread_id": thread_id
                                }

                                # Extract interrupt value (now a structured dict with schema)
                                interrupt_value = None
                                if hasattr(node_output, '__iter__') and not isinstance(node_output, str):
                                    interrupts = list(node_output)
                                    if interrupts:
                                        interrupt_value = interrupts[0]
                                else:
                                    interrupt_value = node_output

                                # Extract actual value from LangGraph Interrupt object
                                # LangGraph's interrupt() returns an Interrupt object with a .value attribute
                                actual_value = interrupt_value
                                if hasattr(interrupt_value, 'value'):
                                    actual_value = interrupt_value.value

                                # Handle structured interrupt value
                                if isinstance(actual_value, dict):
                                    # New format: structured interrupt with schema
                                    interrupt_data["message"] = actual_value.get("message", "Workflow paused")
                                    interrupt_data["data"] = actual_value.get("data", {})

                                    # Include JSON Schema if present
                                    if "resume_schema" in actual_value:
                                        interrupt_data["resume_schema"] = actual_value["resume_schema"]

                                    # Include examples if present
                                    if "examples" in actual_value:
                                        interrupt_data["examples"] = actual_value["examples"]
                                else:
                                    # Legacy format: simple string/value
                                    interrupt_data["message"] = str(actual_value)
                                    interrupt_data["data"] = {}

                                # Publish interrupt event
                                interrupt_event = {
                                    "type": "interrupt",
                                    "data": interrupt_data
                                }
                                await redis_service.publish_event(run_id, interrupt_event)

                                # Append interrupt to chat if chat_id exists
                                if chat_id:
                                    await _append_event_to_chat(chat_id, run_id, interrupt_event, db_session_maker)

                                # Update status
                                await redis_service.set_status(
                                    run_id=run_id,
                                    status="interrupted",
                                    thread_id=thread_id,
                                    organization_id=organization_id,
                                    interrupt_message=interrupt_data["message"]
                                )
                                await persist_run_terminal(
                                    db_session_maker, run_id=run_id, organization_id=organization_id,
                                    status="interrupted",
                                    strict=strict_persistence,
                                )

                                logger.info(f"[RUN {run_id}] Workflow interrupted")
                                return WorkflowExecutionOutcome(status="interrupted")

                            else:
                                # Publish regular node update
                                # Serialize LangChain messages if present
                                serialized_output = serialize_messages(node_output)
                                last_node_name = node_name
                                last_node_output = serialized_output

                                # Debug: Log if output is None
                                if serialized_output is None:
                                    logger.warning(
                                        f"[RUN {run_id}] Node '{node_name}' "
                                        f"output is None. Raw: {type(node_output)}"
                                    )

                                node_update_event = {
                                    "type": "node_update",
                                    "node": node_name,
                                    "output": serialized_output
                                }
                                await redis_service.publish_event(run_id, node_update_event)

                                # Append node update to chat if chat_id exists
                                if chat_id:
                                    await _append_event_to_chat(
                                        chat_id, run_id, node_update_event, db_session_maker
                                    )

                                logger.debug(f"[RUN {run_id}] Node update: {node_name}")

                                # Check for cancellation after each node
                                if await redis_service.is_cancelled(run_id):
                                    logger.info(f"[RUN {run_id}] Cancellation detected, stopping workflow")
                                    raise asyncio.CancelledError("Workflow cancelled by user")

        # Workflow completed successfully
        done_event = {
            "type": "done",
            "data": {"message": "Workflow completed successfully"}
        }
        await redis_service.publish_event(run_id, done_event)

        # Append done event to chat if chat_id exists
        if chat_id:
            await _append_event_to_chat(chat_id, run_id, done_event, db_session_maker)

        await redis_service.set_status(
            run_id=run_id,
            status="completed",
            thread_id=thread_id,
            organization_id=organization_id
        )
        await persist_run_terminal(
            db_session_maker, run_id=run_id, organization_id=organization_id,
            status="completed",
            output_summary={"final_node": last_node_name, "output": last_node_output} if last_node_name else None,
            strict=strict_persistence,
        )

        logger.info(f"[RUN {run_id}] Workflow completed successfully")

        # Update chat status on completion
        if chat_id:
            await _update_chat_on_completion(chat_id, run_id, db_session_maker)

        return WorkflowExecutionOutcome(
            status="succeeded",
            final_node=last_node_name,
            output=last_node_output,
        )

    except Exception as e:
        logger.error(f"[RUN {run_id}] Workflow execution failed: {e}", exc_info=True)

        # Publish error event
        error_event = {
            "type": "error",
            "message": f"Execution failed: {str(e)}"
        }
        await redis_service.publish_event(run_id, error_event)

        # Append error event to chat if chat_id exists
        if chat_id:
            await _append_event_to_chat(chat_id, run_id, error_event, db_session_maker)

        # Update status
        await redis_service.set_status(
            run_id=run_id,
            status="failed",
            thread_id=thread_id,
            organization_id=organization_id,
            error=str(e)
        )
        await persist_run_terminal(
            db_session_maker, run_id=run_id, organization_id=organization_id,
            status="failed", error=str(e),
            strict=strict_persistence,
        )
        if raise_on_error:
            raise
        return WorkflowExecutionOutcome(status="failed")


async def resume_workflow_in_background(
    workflow_def: WorkflowDefinition,
    resume_value: Any,
    config: Dict[str, Any],
    run_id: str,
    thread_id: str,
    organization_id: str,
    user_id: str,
    db_session_maker: Any,
    chat_id: Optional[str] = None,
    timeout: int = DEFAULT_WORKFLOW_TIMEOUT
) -> None:
    """
    Resume workflow in background with timeout and cancellation support.

    Args:
        workflow_def: Workflow definition
        resume_value: Value to resume with
        config: Execution config
        run_id: Unique run ID (same as original)
        thread_id: Thread ID
        organization_id: Organization ID
        user_id: User ID
        db_session_maker: Database session maker
        chat_id: Optional chat ID for storing events (thread_id = chat_id)
        timeout: Maximum execution time in seconds (default: 3600 = 60 minutes)
    """
    redis_service = await get_redis_service()

    # Durable run record (best-effort): flip the existing row interrupted → running
    # (resume reuses the original run_id; the upsert preserves started_at).
    await persist_run_start(
        db_session_maker,
        run_id=run_id,
        organization_id=organization_id,
        user_id=user_id,
        thread_id=thread_id,
        chat_id=chat_id,
    )

    try:
        # Execute with timeout
        await asyncio.wait_for(
            _resume_workflow_core(
                workflow_def=workflow_def,
                resume_value=resume_value,
                config=config,
                run_id=run_id,
                thread_id=thread_id,
                organization_id=organization_id,
                user_id=user_id,
                db_session_maker=db_session_maker,
                chat_id=chat_id
            ),
            timeout=timeout
        )

    except asyncio.TimeoutError:
        logger.error(f"[RUN {run_id}] Workflow resume timed out after {timeout} seconds")

        # Publish timeout event
        timeout_event = {
            "type": "error",
            "message": f"Workflow resume timed out after {timeout} seconds",
            "error_type": "timeout"
        }
        await redis_service.publish_event(run_id, timeout_event)

        # Append timeout event to chat if chat_id exists
        if chat_id:
            await _append_event_to_chat(chat_id, run_id, timeout_event, db_session_maker)

        # Update status
        await redis_service.set_status(
            run_id=run_id,
            status="failed",
            thread_id=thread_id,
            organization_id=organization_id,
            error=f"Timeout after {timeout} seconds"
        )
        await persist_run_terminal(
            db_session_maker, run_id=run_id, organization_id=organization_id,
            status="failed", error=f"Timeout after {timeout} seconds",
        )

    except asyncio.CancelledError:
        logger.info(f"[RUN {run_id}] Workflow resume was cancelled")

        # Publish cancelled event
        cancel_info = await redis_service.get_cancel_info(run_id)
        cancelled_event = {
            "type": "cancelled",
            "data": cancel_info
        }
        await redis_service.publish_event(run_id, cancelled_event)

        # Append cancelled event to chat if chat_id exists
        if chat_id:
            await _append_event_to_chat(chat_id, run_id, cancelled_event, db_session_maker)

        # Update status
        await redis_service.set_status(
            run_id=run_id,
            status="cancelled",
            thread_id=thread_id,
            organization_id=organization_id
        )
        await persist_run_terminal(
            db_session_maker, run_id=run_id, organization_id=organization_id,
            status="cancelled",
        )

    except Exception as e:
        logger.error(f"[RUN {run_id}] Workflow resume failed: {e}", exc_info=True)

        # Publish error event
        error_event = {
            "type": "error",
            "message": f"Resume failed: {str(e)}"
        }
        await redis_service.publish_event(run_id, error_event)

        # Append error event to chat if chat_id exists
        if chat_id:
            await _append_event_to_chat(chat_id, run_id, error_event, db_session_maker)

        # Update status
        await redis_service.set_status(
            run_id=run_id,
            status="failed",
            thread_id=thread_id,
            organization_id=organization_id,
            error=str(e)
        )
        await persist_run_terminal(
            db_session_maker, run_id=run_id, organization_id=organization_id,
            status="failed", error=str(e),
        )


async def _resume_workflow_core(
    workflow_def: WorkflowDefinition,
    resume_value: Any,
    config: Dict[str, Any],
    run_id: str,
    thread_id: str,
    organization_id: str,
    user_id: str,
    db_session_maker: Any,
    chat_id: Optional[str] = None
) -> None:
    """Core workflow resumption logic with cancellation support."""
    redis_service = await get_redis_service()

    try:
        # Note: "resumed" event already published by resume endpoint
        # Update status to running
        await redis_service.set_status(
            run_id=run_id,
            status="running",
            thread_id=thread_id,
            organization_id=organization_id
        )

        # Create new DB session for background task
        async with db_session_maker() as db:
            # Build workflow (resume doesn't support token streaming)
            # Pass db_session_maker for parallel node execution
            builder = WorkflowBuilder(
                db=db,
                organization_id=organization_id,
                user_id=user_id,
                run_id=run_id,  # For node_started/node_retry/node_error events
                redis_service=redis_service,  # For publishing node lifecycle events
                db_session_maker=db_session_maker  # ⭐ For parallel node DB isolation
            )
            # The resume rebuilds the graph, so it needs the same context the start had — a
            # sub-workflow node downstream of an interrupt would otherwise refuse on a run that
            # had been executing happily until somebody answered a question.
            builder.execution_context = PlatformExecutionContext(
                organization_id=organization_id, user_id=user_id, trigger_source="manual"
            )

            graph = await builder.build_workflow(workflow_def)

            # Resume workflow with Command
            # Note: node_started/node_retry/node_error events are published
            # directly to Redis from workflow_engine wrapper
            last_node_name = None       # captured for the durable output_summary
            last_node_output = None
            async for chunk in graph.astream(
                Command(resume=resume_value),
                config=config,
                stream_mode="updates"
            ):
                # Handle chunk and publish to Redis (same logic as execute)
                if isinstance(chunk, dict):
                    for node_name, node_output in chunk.items():
                        if node_name not in ["__start__", "__end__"]:
                            if node_name == "__interrupt__":
                                # Handle another interrupt
                                # Initialize interrupt data with thread_id
                                interrupt_data = {
                                    "thread_id": thread_id
                                }

                                # Extract interrupt value (now a structured dict with schema)
                                interrupt_value = None
                                if hasattr(node_output, '__iter__') and not isinstance(node_output, str):
                                    interrupts = list(node_output)
                                    if interrupts:
                                        interrupt_value = interrupts[0]
                                else:
                                    interrupt_value = node_output

                                # Extract actual value from LangGraph Interrupt object
                                # LangGraph's interrupt() returns an Interrupt object with a .value attribute
                                actual_value = interrupt_value
                                if hasattr(interrupt_value, 'value'):
                                    actual_value = interrupt_value.value

                                # Handle structured interrupt value
                                if isinstance(actual_value, dict):
                                    # New format: structured interrupt with schema
                                    interrupt_data["message"] = actual_value.get("message", "Workflow paused")
                                    interrupt_data["data"] = actual_value.get("data", {})

                                    # Include JSON Schema if present
                                    if "resume_schema" in actual_value:
                                        interrupt_data["resume_schema"] = actual_value["resume_schema"]

                                    # Include examples if present
                                    if "examples" in actual_value:
                                        interrupt_data["examples"] = actual_value["examples"]
                                else:
                                    # Legacy format: simple string/value
                                    interrupt_data["message"] = str(actual_value)
                                    interrupt_data["data"] = {}

                                interrupt_event = {
                                    "type": "interrupt",
                                    "data": interrupt_data
                                }
                                await redis_service.publish_event(run_id, interrupt_event)

                                # Append interrupt event to chat if chat_id exists
                                if chat_id:
                                    await _append_event_to_chat(chat_id, run_id, interrupt_event, db_session_maker)

                                await redis_service.set_status(
                                    run_id=run_id,
                                    status="interrupted",
                                    thread_id=thread_id,
                                    organization_id=organization_id,
                                    interrupt_message=interrupt_data["message"]
                                )
                                await persist_run_terminal(
                                    db_session_maker, run_id=run_id, organization_id=organization_id,
                                    status="interrupted",
                                )

                                logger.info(f"[RUN {run_id}] Workflow interrupted again")
                                return

                            else:
                                # Regular node update
                                node_update_event = {
                                    "type": "node_update",
                                    "node": node_name,
                                    "output": node_output
                                }
                                await redis_service.publish_event(run_id, node_update_event)
                                last_node_name = node_name
                                last_node_output = serialize_messages(node_output)

                                # Append node update event to chat if chat_id exists
                                if chat_id:
                                    await _append_event_to_chat(chat_id, run_id, node_update_event, db_session_maker)

                                # Check for cancellation after each node
                                if await redis_service.is_cancelled(run_id):
                                    logger.info(f"[RUN {run_id}] Cancellation detected during resume, stopping workflow")
                                    raise asyncio.CancelledError("Workflow cancelled by user")

        # Workflow completed
        done_event = {
            "type": "done",
            "data": {"message": "Workflow completed successfully"}
        }
        await redis_service.publish_event(run_id, done_event)

        # Append done event to chat if chat_id exists
        if chat_id:
            await _append_event_to_chat(chat_id, run_id, done_event, db_session_maker)

        await redis_service.set_status(
            run_id=run_id,
            status="completed",
            thread_id=thread_id,
            organization_id=organization_id
        )
        await persist_run_terminal(
            db_session_maker, run_id=run_id, organization_id=organization_id,
            status="completed",
            output_summary={"final_node": last_node_name, "output": last_node_output} if last_node_name else None,
        )

        logger.info(f"[RUN {run_id}] Workflow resumed and completed successfully")

        # Update chat status on completion
        if chat_id:
            await _update_chat_on_completion(chat_id, run_id, db_session_maker)

    except Exception as e:
        logger.error(f"[RUN {run_id}] Workflow resume failed: {e}", exc_info=True)

        # Publish error event
        error_event = {
            "type": "error",
            "message": f"Resume failed: {str(e)}"
        }
        await redis_service.publish_event(run_id, error_event)

        # Append error event to chat if chat_id exists
        if chat_id:
            await _append_event_to_chat(chat_id, run_id, error_event, db_session_maker)

        # Update status
        await redis_service.set_status(
            run_id=run_id,
            status="failed",
            thread_id=thread_id,
            organization_id=organization_id,
            error=str(e)
        )
        await persist_run_terminal(
            db_session_maker, run_id=run_id, organization_id=organization_id,
            status="failed", error=str(e),
        )


# ==================== Chat Integration Helper Functions ====================

async def _append_event_to_chat(
    chat_id: str,
    run_id: str,
    event: Dict[str, Any],
    db_session_maker: Any
) -> None:
    """
    Append a Redis event to the AI message content array.

    This function stores the same event objects published to Redis
    into the chat AI message content array for persistence.

    Args:
        chat_id: Chat ID
        run_id: Run ID
        event: Event object to append (same structure as Redis events)
        db_session_maker: Database session maker
    """
    try:
        from ..services.chat_service import ChatService
        import uuid

        # Append event to content
        async with db_session_maker() as db:
            await ChatService.update_ai_message_in_chat(
                chat_id=uuid.UUID(chat_id),
                run_id=run_id,
                content=[event],  # Single event
                append_content=True,  # Append to existing content
                db=db,
            )
            await db.commit()

        logger.debug(f"Appended event {event.get('type')} to chat {chat_id}")

    except Exception as e:
        logger.error(f"Failed to append event to chat: {e}", exc_info=True)
        # Don't raise - chat update failure shouldn't fail the workflow


async def _update_chat_on_completion(
    chat_id: str,
    run_id: str,
    db_session_maker: Any
) -> None:
    """
    Update chat AI message status and clear running_id on successful completion.

    Note: Event content is already appended progressively during execution,
    so we only need to update the running_status and clear running_id.

    Args:
        chat_id: Chat ID
        run_id: Run ID
        db_session_maker: Database session maker
    """
    try:
        from ..services.chat_service import ChatService
        from ..models.chat_schemas import RunningStatus
        import uuid

        # Update AI message status and clear running_id
        async with db_session_maker() as db:
            # Update status to COMPLETED (content is already populated from events)
            await ChatService.update_ai_message_in_chat(
                chat_id=uuid.UUID(chat_id),
                run_id=run_id,
                running_status=RunningStatus.COMPLETED,
                db=db,
            )

            # Clear running_id
            await ChatService.clear_chat_running(
                chat_id=uuid.UUID(chat_id),
                db=db,
            )

            # Commit changes
            await db.commit()

        logger.info(f"Chat {chat_id} marked as completed - run_id: {run_id}")

    except Exception as e:
        logger.error(f"Failed to update chat on completion: {e}", exc_info=True)
        # Don't raise - chat update failure shouldn't fail the workflow


async def _update_chat_on_error(
    chat_id: str,
    run_id: str,
    error_message: str,
    db_session_maker: Any
) -> None:
    """
    Update chat AI message with error and clear running_id on failure.

    Args:
        chat_id: Chat ID
        run_id: Run ID
        error_message: Error message
        db_session_maker: Database session maker
    """
    try:
        from ..services.chat_service import ChatService
        from ..models.chat_schemas import RunningStatus
        import uuid

        # Prepare error content
        content = [{
            "type": "error",
            "message": error_message
        }]

        # Update AI message in chat
        async with db_session_maker() as db:
            await ChatService.update_ai_message_in_chat(
                chat_id=uuid.UUID(chat_id),
                run_id=run_id,
                running_status=RunningStatus.ERROR,
                content=content,
                append_content=False,  # Replace with error
                db=db,
            )

            # Clear running_id
            await ChatService.clear_chat_running(
                chat_id=uuid.UUID(chat_id),
                db=db,
            )

            # Commit changes
            await db.commit()

        logger.info(f"Chat {chat_id} updated on error - run_id: {run_id}")

    except Exception as e:
        logger.error(f"Failed to update chat on error: {e}", exc_info=True)
        # Don't raise - chat update failure shouldn't fail the error handling
