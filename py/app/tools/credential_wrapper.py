"""
Credential Wrapper for LangChain Tools

Wraps @tool decorated functions with automatic credential resolution.
This ensures all tool executions go through proper authentication.

Author: ModuleX Team
Date: 2025-01-26
"""

import logging
from typing import Any, Dict, Optional
from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel

from app.tools.tool_executor import ToolExecutor

logger = logging.getLogger(__name__)


def wrap_tool_with_credentials(
    tool: BaseTool,
    integration_name: str,
    service_name: str,
    executor: ToolExecutor,
    credential_id: Optional[str] = None
) -> BaseTool:
    """
    Wrap a LangChain @tool decorated function with credential resolution.

    This wrapper intercepts tool calls and:
    1. Resolves credentials (user credential)
    2. Injects authentication data (api_key, token, etc.)
    3. Executes the original tool with authenticated params
    4. Returns the result

    Args:
        tool: Original @tool decorated BaseTool instance
        integration_name: Integration name (e.g., 'tavily', 'github')
        service_name: Service/action name (e.g., 'web_search', 'create_issue')
        executor: ToolExecutor instance for credential resolution
        credential_id: Optional specific credential ID to use

    Returns:
        Wrapped BaseTool with credential resolution

    Example:
        >>> from app.tools.tavily.tools import web_search
        >>> wrapped = wrap_tool_with_credentials(
        ...     tool=web_search,
        ...     integration_name='tavily',
        ...     service_name='web_search',
        ...     executor=executor,
        ...     credential_id='cred_123'
        ... )
        >>> result = await wrapped.ainvoke({"query": "AI news"})
    """

    # Get the original tool's schema
    # We'll store the original tool itself, not extract a function from it
    # This is because LangChain tools should be called via ainvoke(), not directly
    logger.info(f"[CREDENTIAL_WRAPPER] Wrapping tool: {tool.name} (type: {type(tool).__name__})")

    original_tool = tool
    original_schema = tool.args_schema

    # Create new schema WITHOUT credential fields
    # Credential fields like 'api_key', 'token', 'auth_token' are injected by wrapper
    # so they should NOT be in the wrapped tool's schema
    if original_schema:
        # Get original fields
        original_fields = original_schema.__fields__

        # Exclude credential-related fields (these are injected by wrapper)
        credential_fields = {'api_key', 'token', 'auth_token', 'access_token', 'bearer_token', 'auth_type', 'auth_data'}
        filtered_fields = {
            name: field
            for name, field in original_fields.items()
            if name not in credential_fields
        }

        # Create new schema without credential fields
        from pydantic import create_model
        wrapped_schema = create_model(
            f"{original_schema.__name__}_Wrapped",
            **{
                name: (field.annotation, field.default if field.is_required() == False else ...)
                for name, field in filtered_fields.items()
            }
        )
    else:
        wrapped_schema = None

    async def wrapped_func(**kwargs: Any) -> Any:
        """
        Wrapped function that adds credential resolution.

        This function:
        1. Receives tool parameters (WITHOUT api_key/token)
        2. Calls executor to resolve credentials and inject auth data
        3. Executes original tool with authenticated parameters
        4. Returns result
        """
        logger.info(
            f"[CREDENTIAL_WRAPPER] Executing {integration_name}.{service_name} "
            f"with credential resolution"
        )
        logger.info(f"[CREDENTIAL_WRAPPER] Input params (before auth): {list(kwargs.keys())}")

        # Execute via ToolExecutor (handles credential resolution + execution)
        # Pass the original_tool instead of extracted function
        result = await executor.execute_tool(
            integration_name=integration_name,
            service_name=service_name,
            tool_function=original_tool,
            tool_params=kwargs,
            credential_id=credential_id
        )

        logger.info(f"[CREDENTIAL_WRAPPER] Execution complete for {integration_name}.{service_name}")

        # Return the result from execution_data
        return result.get("result")

    # Create new StructuredTool with same metadata but wrapped function
    # Use wrapped_schema (without credential fields) instead of original_schema
    wrapped_tool = StructuredTool(
        name=tool.name,
        description=tool.description,
        func=wrapped_func,
        coroutine=wrapped_func,  # For async execution
        args_schema=wrapped_schema,  # ✅ Schema without credential fields!
        return_direct=tool.return_direct if hasattr(tool, 'return_direct') else False
    )

    logger.info(
        f"[CREDENTIAL_WRAPPER] Created wrapped tool: {integration_name}.{service_name} "
        f"(credential_id: {credential_id or 'auto'})"
    )

    return wrapped_tool
