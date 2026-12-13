"""
LangChain Tool Executor with Credential Resolution

This module provides a unified interface for executing LangChain @tool decorated functions
with automatic credential resolution and authentication handling.

The ToolExecutor class:
1. Fetches appropriate credentials for the tool
2. Handles different authentication types (oauth2, api_key, bearer_token )
3. Executes the tool with the resolved credentials
4. Logs usage for local analytics

Author: ModuleX Team
Date: 2025-01-24
Updated: 2025-01-26 - Refactored to LangChain @tool pattern
"""

import inspect
import logging
import uuid
from typing import Any, Callable, Dict, Optional
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.credential_resolution_service import (
    get_credential_for_integration,
    NoCredentialFoundError,
    CredentialResolutionError
)
from app.core.config import _get_secret
from app.services.credential_service import normalize_auth_data, strip_envvar_prefix
from app.services.usage_service import UsageService
from app.services.integration_loader import get_integration_loader

logger = logging.getLogger(__name__)


_AUTH_DATA_SKIP_KEYS = frozenset({"auth_type", "auth_data"})


def _tool_param_names(tool_function: Callable) -> set[str]:
    """Return the set of named parameters the tool function accepts.

    Works for both LangChain ``BaseTool`` (via ``.args`` dict) and plain
    async/sync callables (via ``inspect.signature``). Returns an empty
    set if introspection fails — caller should treat that as "no auto
    injection."
    """
    from langchain_core.tools import BaseTool
    if isinstance(tool_function, BaseTool):
        try:
            return set(tool_function.args.keys())
        except Exception:
            return set()
    try:
        return set(inspect.signature(tool_function).parameters.keys())
    except (TypeError, ValueError):
        return set()


def inject_auth_data_into_signature(
    tool_function: Callable,
    auth_data: dict[str, Any],
    call_kwargs: dict[str, Any],
) -> None:
    """Auto-inject auth_data values into ``call_kwargs`` for any parameter
    the tool function declares whose value the caller did not supply.

    Brief #018. Mutates ``call_kwargs`` in place. LLM-supplied values
    win (we only fill missing entries). ``auth_type`` and ``auth_data``
    are never overwritten — they're plumbed through by
    ``_prepare_tool_params``.
    """
    param_names = _tool_param_names(tool_function)
    for name in param_names:
        if name in _AUTH_DATA_SKIP_KEYS:
            continue
        if name in call_kwargs:
            continue
        if name in auth_data and auth_data[name] is not None:
            call_kwargs[name] = auth_data[name]


def inject_server_secrets(
    auth_data: dict[str, Any],
    matched_schema: Optional[dict[str, Any]],
    integration_name: str,
) -> None:
    """Resolve server-level secrets into ``auth_data`` in place (brief #021).

    An EnvVar flagged ``inject_into_auth_data`` **and** ``only_for_custom``
    is a single managed secret that serves every user (e.g. google_ads
    ``GOOGLE_ADS_DEVELOPER_TOKEN``), so it lives in the server env / Key
    Vault rather than on each stored credential. Resolved via
    ``_get_secret`` and written under the stripped key form.

    Called BEFORE ``normalize_auth_data`` so writing one key form is
    enough — normalize then bridges the raw form. Mutates the
    freshly-decrypted per-call ``auth_data`` only; the value is never
    re-encrypted or persisted, so the secret stays out of ciphertext and a
    rotated Azure value is picked up on the next call. A value already in
    ``auth_data`` is never overridden (defensive — respects a
    developer_token that somehow reached the credential). No-op for the
    ~80 integrations that set neither flag. Runtime schemas are plain
    dicts, so every access is ``.get``.
    """
    if not matched_schema:
        return
    for ev in matched_schema.get("setup_environment_variables", []):
        if not (ev.get("inject_into_auth_data") and ev.get("only_for_custom")):
            continue
        raw = ev.get("name", "")
        stripped = strip_envvar_prefix(raw, integration_name)
        if raw in auth_data or stripped in auth_data:
            continue
        val = _get_secret(raw)
        if val:
            auth_data[stripped] = val


class ToolExecutionError(Exception):
    """Base exception for tool execution errors"""
    pass


class ToolExecutor:
    """
    Universal LangChain tool executor with automatic credential resolution.

    This class handles the complete lifecycle of tool execution:
    1. Credential resolution (get_credential_for_integration)
    2. Authentication handling based on auth_type
    3. Tool execution with proper error handling
    4. Usage logging

    Usage:
        >>> # Initialize executor (can be reused for multiple tool calls)
        >>> executor = ToolExecutor(
        ...     db=db_session,
        ...     organization_id="org_123",
        ...     user_id="user_456"
        ... )
        >>>
        >>> # Execute a tool
        >>> result = await executor.execute_tool(
        ...     integration_name="github",
        ...     service_name="create_issue",
        ...     tool_function=github_create_issue_function,
        ...     tool_params={"owner": "foo", "repo": "bar", "title": "Bug"},
        ...     credential_id="cred_789"  # Optional
        ... )
    """

    def __init__(
        self,
        db: AsyncSession,
        organization_id: str,
        user_id: str,
        composer_chat_id: Optional[str] = None,
        mcp_request_identity: Any = None,
    ):
        """
        Initialize LangChain tool executor.

        Args:
            db: Database session (shared for all tool calls)
            organization_id: Organization ID
            user_id: User ID executing the tool
            composer_chat_id: Optional chat that initiated this execution
                (assistant/composer direct execution). Stamped onto
                credential_usage_logs for per-chat usage attribution. None for
                workflow-run tool nodes (unchanged behavior).
        """
        self.db = db
        self.organization_id = organization_id
        self.user_id = user_id
        self.composer_chat_id = composer_chat_id
        self.mcp_request_identity = mcp_request_identity

    async def execute_tool(
        self,
        integration_name: str,
        service_name: str,
        tool_function: Callable,
        tool_params: Dict[str, Any],
        credential_id: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Execute a LangChain tool with automatic credential resolution.

        This method:
        1. Resolves the appropriate credential for the integration
        2. Extracts authentication data based on auth_type
        3. Calls the tool function with authenticated parameters
        4. Handles errors and logs usage

        Args:
            integration_name: Name of integration (e.g., 'github', 'tavily')
            service_name: Service/action name (e.g., 'create_issue', 'web_search')
            tool_function: The actual tool function to execute (@tool decorated)
            tool_params: Parameters for the tool (without credential_id)
            credential_id: Optional specific credential ID to use

        Returns:
            Dict with execution result:
            {
                "success": bool,
                "result": Any,  # Tool function result
                "credential_id": str,
                "auth_type": str,
                "metadata": dict
            }

        Raises:
            NoCredentialFoundError: If no credential found

            ToolExecutionError: If tool execution fails
        """
        try:
            # Step 1: Resolve credential and get execution data
            logger.info(
                f"Resolving credential for {integration_name}/{service_name} "
                f"(org: {self.organization_id}, user: {self.user_id}, "
                f"credential_id: {credential_id})"
            )

            execution_data = await get_credential_for_integration(
                db=self.db,
                organization_id=self.organization_id,
                integration_name=integration_name,
                integration_type="tool",
                user_id=self.user_id,
                service_name=service_name,
                credential_id=credential_id
            )

            # Step 2: Extract authentication info
            auth_type = execution_data["auth_type"]
            auth_data = execution_data["auth_data"]
            resolved_credential_id = execution_data["credential_id"]

            logger.info(
                f"Credential resolved: {resolved_credential_id} "
                f"(auth_type: {auth_type})"
            )

            # Bridge raw EnvVar.name <-> stripped key forms so tools.py
            # functions see both (brief #016). The UI ships raw names
            # (POSTHOG_BASE_URL); historical tools read stripped form
            # (base_url). Normalizing here makes the dict bidirectional
            # before it reaches the @tool function.
            try:
                integration = await get_integration_loader().get_integration(integration_name)
                matched_schema = next(
                    (s for s in integration.get("auth_schemas", [])
                     if s.get("auth_type") == auth_type),
                    None,
                )
                # Inject server-level secrets (e.g. google_ads developer
                # token) from the server env before normalize bridges the
                # raw<->stripped key forms (brief #021). In-memory only.
                inject_server_secrets(auth_data, matched_schema, integration_name)
                auth_data = normalize_auth_data(auth_data, integration_name, matched_schema)
            except Exception as exc:
                # Loader failure must not break tool execution; proceed
                # with un-normalized auth_data and log.
                logger.warning(
                    f"normalize_auth_data skipped for {integration_name}: {exc}"
                )

            # Step 3: Prepare tool parameters with authentication
            authenticated_params = self._prepare_tool_params(
                auth_type=auth_type,
                auth_data=auth_data,
                tool_params=tool_params
            )

            # Step 3b (brief #018): inject auth_data fields whose names match
            # the tool function's declared parameters when the LLM (or earlier
            # step) did not supply them. This DRYs out credential-scoped action
            # parameters like PostHog's project_id, which the user enters once
            # at credential creation but the LLM would otherwise have to
            # supply on every call.
            inject_auth_data_into_signature(
                tool_function, auth_data, authenticated_params
            )

            # Step 4: Execute the tool
            logger.info(f"Executing tool {integration_name}/{service_name}")

            try:
                # Check if tool_function is a BaseTool or a regular callable
                from langchain_core.tools import BaseTool

                if isinstance(tool_function, BaseTool):
                    # LangChain BaseTool - use ainvoke()
                    logger.info(f"[TOOL_EXECUTOR] Calling BaseTool.ainvoke() with params: {list(authenticated_params.keys())}")
                    result = await tool_function.ainvoke(authenticated_params)
                else:
                    # Regular async function - call directly
                    logger.info(f"[TOOL_EXECUTOR] Calling function directly with params: {list(authenticated_params.keys())}")
                    result = await tool_function(**authenticated_params)
            except Exception as tool_error:
                logger.error(
                    f"Tool execution failed: {str(tool_error)}",
                    exc_info=True
                )

                # Log failed usage if required
                if execution_data.get("requires_post_execution_logging"):

                    await self._log_tool_usage(
                        credential_id=resolved_credential_id,
                        integration_name=integration_name,
                        service_name=service_name,
                        success=False,
                        auth_type=auth_type,
                        metadata={"error": str(tool_error)}
                    )

                raise ToolExecutionError(
                    f"Tool execution failed: {str(tool_error)}"
                ) from tool_error

            # Step 5: Log successful usage if required
            if execution_data.get("requires_post_execution_logging"):

                await self._log_tool_usage(
                    credential_id=resolved_credential_id,
                    integration_name=integration_name,
                    service_name=service_name,
                    success=True,
                    auth_type=auth_type,
                    metadata={"result_summary": self._summarize_result(result)}
                )

            # Step 6: Return execution result
            return {
                "success": True,
                "result": result,
                "credential_id": resolved_credential_id,
                "auth_type": auth_type,
                "metadata": {
                    "integration_name": integration_name,
                    "service_name": service_name,
                    "organization_id": self.organization_id,
                    "user_id": self.user_id
                }
            }

        except NoCredentialFoundError as e:
            logger.error(f"No credential found: {str(e)}")
            raise

        except CredentialResolutionError as e:
            logger.error(f"Credential resolution error: {str(e)}")
            raise ToolExecutionError(
                f"Credential resolution failed: {str(e)}"
            ) from e

        except ToolExecutionError:
            # Re-raise tool execution errors
            raise

        except Exception as e:
            logger.error(
                f"Unexpected error during tool execution: {str(e)}",
                exc_info=True
            )
            raise ToolExecutionError(
                f"Unexpected error: {str(e)}"
            ) from e

    def _prepare_tool_params(
        self,
        auth_type: str,
        auth_data: Dict[str, Any],
        tool_params: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Prepare tool parameters with authentication data.

        Different auth types require different parameter formats:
        - api_key: Add api_key to params
        - oauth2: Add access_token to params
        - bearer_token: Add token to params


        Args:
            auth_type: Type of authentication
            auth_data: Decrypted authentication data
            tool_params: Original tool parameters

        Returns:
            Tool parameters with authentication added
        """
        # Copy params to avoid modifying original
        authenticated_params = tool_params.copy()

        logger.info(f"[TOOL_EXECUTOR] auth_type={auth_type} auth_data_keys={list(auth_data.keys())}")

        # Always add auth_type and auth_data for tools that need them (e.g., Google Drive)
        authenticated_params["auth_type"] = auth_type
        authenticated_params["auth_data"] = auth_data

        if auth_type == "public":
            authenticated_params.pop("api_key", None)
            return authenticated_params
        if auth_type == "api_key":
            # For API key auth, add the API key
            api_key_value = auth_data.get("api_key")
            authenticated_params["api_key"] = api_key_value

            # Inject additional credential fields as defaults (e.g. project_id, base_url).
            # Only fills in fields that are None or missing in tool_params, so
            # per-node overrides are still respected.
            for key, value in auth_data.items():
                if key != "api_key" and value is not None:
                    if authenticated_params.get(key) is None:
                        authenticated_params[key] = value

        elif auth_type == "oauth2":
            # For OAuth2, add the access token
            authenticated_params["access_token"] = auth_data.get("access_token")

        elif auth_type == "bearer_token":
            # For bearer token, add the token
            authenticated_params["token"] = auth_data.get("token")

        elif auth_type == "custom":
            # For custom auth, inject all credential fields as defaults.
            # Only fills in fields that are None or missing in tool_params, so
            # per-node overrides are still respected.
            for key, value in auth_data.items():
                if value is not None:
                    if authenticated_params.get(key) is None:
                        authenticated_params[key] = value

        else:
            # Unknown auth type - log warning but continue
            logger.warning(f"Unknown auth_type: {auth_type}")
            # Add all auth_data as-is
            authenticated_params.update(auth_data)

        logger.info(f"[TOOL_EXECUTOR_DEBUG] Final authenticated_params keys: {list(authenticated_params.keys())}")

        return authenticated_params

    async def _log_tool_usage(
        self,
        credential_id: str,
        integration_name: str,
        service_name: str,
        success: bool,
        auth_type: str,
        metadata: Optional[Dict[str, Any]] = None
    ) -> None:
        """
        Log tool usage via UsageService.

        This is called automatically for tools that require logging
        (determined by requires_post_execution_logging flag).

        Args:
            credential_id: Credential ID used
            integration_name: Integration name
            service_name: Service/action name
            success: Whether execution succeeded
            auth_type: Authentication type used

            metadata: Additional metadata to log
        """
        try:
            usage_service = UsageService(self.db)

            await usage_service.record_usage(
                user_id=None if self.mcp_request_identity is not None else self.user_id,
                organization_id=self.organization_id,
                credential_id=uuid.UUID(credential_id),
                integration_name=integration_name,
                integration_type="tool",
                service_name=service_name,
                auth_type=auth_type,
                success=success,
                error_message=metadata.get("error") if metadata and not success else None,
                composer_chat_id=self.composer_chat_id,
                mcp_request_identity=self.mcp_request_identity,
            )

            logger.info(
                f"Logged tool usage: {integration_name}/{service_name} "
                f"(success: {success})"
            )

        except Exception as e:
            # Don't fail the entire operation if logging fails
            logger.error(
                f"Failed to log tool usage: {str(e)}",
                exc_info=True
            )
            await self.db.rollback()
            if self.mcp_request_identity is not None:
                raise

    def _summarize_result(self, result: Any) -> str:
        """
        Create a summary of the tool result for logging.

        Args:
            result: Tool execution result

        Returns:
            String summary of the result
        """
        if isinstance(result, dict):
            # For dict results, include key info
            keys = list(result.keys())[:5]  # First 5 keys
            return f"Dict with keys: {keys}"
        elif isinstance(result, list):
            return f"List with {len(result)} items"
        elif isinstance(result, str):
            return f"String ({len(result)} chars)"
        else:
            return f"{type(result).__name__}"


# ==================== Convenience Functions ====================

async def execute_tool(
    db: AsyncSession,
    organization_id: str,
    user_id: str,
    integration_name: str,
    service_name: str,
    tool_function: Callable,
    tool_params: Dict[str, Any],
    credential_id: Optional[str] = None
) -> Dict[str, Any]:
    """
    Convenience function for executing a LangChain tool.

    This is a shorthand for creating an executor and calling execute_tool.
    Use ToolExecutor directly if you need to execute multiple tools.

    Args:
        db: Database session
        organization_id: Organization ID
        user_id: User ID
        integration_name: Integration name
        service_name: Service/action name
        tool_function: Tool function to execute (@tool decorated)
        tool_params: Tool parameters
        credential_id: Optional credential ID

    Returns:
        Execution result dictionary

    Example:
        >>> result = await execute_tool(
        ...     db=db,
        ...     organization_id="org_123",
        ...     user_id="user_456",
        ...     integration_name="github",
        ...     service_name="create_issue",
        ...     tool_function=create_issue,
        ...     tool_params={"owner": "foo", "repo": "bar", "title": "Bug"}
        ... )
    """
    executor = ToolExecutor(
        db=db,
        organization_id=organization_id,
        user_id=user_id
    )

    return await executor.execute_tool(
        integration_name=integration_name,
        service_name=service_name,
        tool_function=tool_function,
        tool_params=tool_params,
        credential_id=credential_id
    )
