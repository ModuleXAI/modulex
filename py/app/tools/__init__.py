"""
Tools Package - LangChain Advanced Schema Definition

All tools are now built using LangChain's @tool decorator with Pydantic schemas
for advanced type safety and validation.

Main exports:
- ToolExecutor: Main executor class for credential resolution
- execute_tool: Convenience function for one-off execution
- ToolExecutionError: Base exception for execution errors

Auto-Loader (ZERO CONFIG - RECOMMENDED):
- AutoToolFactory: Factory for auto-loading @tool decorated functions
- create_tools_auto: Create tools from integration names
- create_tools_from_db_list: Create tools from database list (MOST COMMON)
- get_available_integrations: List all available integrations
- get_available_actions: Get actions for an integration

Architecture:
- All tools use @tool decorator from langchain_core.tools
- All tools have Pydantic BaseModel schemas for input validation
- Auto-loader directly imports @tool decorated functions
- No manual configuration needed - reads from JSON catalogs

Usage:
    >>> # Basic executor usage
    >>> from app.tools import ToolExecutor
    >>> executor = ToolExecutor(db, org_id, user_id)
    >>> result = await executor.execute_tool(...)

    >>> # Auto-loader (ZERO CONFIG - RECOMMENDED) ⭐
    >>> from app.tools import create_tools_from_db_list
    >>> tool_definitions = [
    ...     {"integration_name": "github", "service_name": "create_issue"},
    ...     {"integration_name": "github", "service_name": "list_repositories", "credential_id": "cred_123"},
    ...     {"integration_name": "tavily", "service_name": "web_search"}
    ... ]
    >>> tools = await create_tools_from_db_list(db, org_id, user_id, tool_definitions)
    >>> agent = create_agent(model, tools, name="assistant")

    >>> # Direct tool import (for advanced users)
    >>> from app.tools.github.tools import create_issue, list_repositories
    >>> from app.tools.tavily.tools import web_search
    >>> tools = [create_issue, list_repositories, web_search]
    >>> agent = create_agent(model, tools, name="assistant")
"""

from app.tools.tool_executor import (
    ToolExecutor,
    execute_tool,
    ToolExecutionError
)

from app.tools.auto_loader import (
    AutoToolFactory,
    create_tools_auto,
    create_tools_from_db_list,
    get_available_integrations,
    get_available_actions
)

__all__ = [
    # Core executor (LangChain @tool compatible)
    "ToolExecutor",
    "execute_tool",
    "ToolExecutionError",

    # Auto-loader (ZERO CONFIG - reads from JSON!) ⭐ RECOMMENDED
    "AutoToolFactory",
    "create_tools_auto",
    "create_tools_from_db_list",
    "get_available_integrations",
    "get_available_actions",
]
