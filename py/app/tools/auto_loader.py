"""
Auto Tool Loader - Load LangChain Tools from Integration Catalog

Automatically loads LangChain @tool decorated functions from integration JSON files.
All tools are now defined with @tool decorator and Pydantic schemas!

Usage:
    >>> tools = await create_tools_auto(db, org_id, user_id, ["github", "tavily"])
    >>> agent = create_agent(model, tools, name="assistant")

Author: ModuleX Team
Date: 2025-01-24
Updated: 2025-01-26 - Migrated to LangChain @tool decorator
"""

import json
import logging
import importlib
from pathlib import Path
from typing import List, Dict, Any, Callable, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from langchain_core.tools import BaseTool

from app.tools.tool_executor import ToolExecutor

logger = logging.getLogger(__name__)


class MCPToolWrapper(BaseTool):
    """
    Wrapper for MCP tools that parses JSON text responses.

    MCP tools return responses as TextContent with stringified JSON.
    This wrapper parses the JSON to return structured data like native tools.
    """

    wrapped_tool: BaseTool

    def __init__(self, tool: BaseTool):
        super().__init__(
            name=tool.name,
            description=tool.description or "",
            wrapped_tool=tool
        )
        # Copy args_schema if available
        if hasattr(tool, 'args_schema') and tool.args_schema:
            self.args_schema = tool.args_schema

    def _run(self, **kwargs):
        """Sync run - delegates to wrapped tool and parses response."""
        # Pass kwargs as input dict to invoke
        result = self.wrapped_tool.invoke(kwargs)
        return self._parse_mcp_response(result)

    async def _arun(self, **kwargs):
        """Async run - delegates to wrapped tool and parses response."""
        # Pass kwargs as input dict to ainvoke
        result = await self.wrapped_tool.ainvoke(kwargs)
        return self._parse_mcp_response(result)

    def _parse_mcp_response(self, result):
        """
        Parse MCP response from TextContent format.

        MCP tools return results like:
        [{"type": "text", "text": "{\"key\": \"value\"}"}]

        This extracts and parses the JSON from the text field.
        """
        try:
            # Handle list of content blocks (MCP format)
            if isinstance(result, list) and len(result) > 0:
                first_item = result[0]

                # Check if it's a TextContent-like dict
                if isinstance(first_item, dict) and first_item.get("type") == "text":
                    text_content = first_item.get("text", "")

                    # Try to parse as JSON
                    if isinstance(text_content, str) and text_content.strip().startswith("{"):
                        try:
                            return json.loads(text_content)
                        except json.JSONDecodeError:
                            return text_content
                    return text_content

                # Check if it's a TextContent object with text attribute
                if hasattr(first_item, "type") and first_item.type == "text":
                    text_content = getattr(first_item, "text", "")

                    if isinstance(text_content, str) and text_content.strip().startswith("{"):
                        try:
                            return json.loads(text_content)
                        except json.JSONDecodeError:
                            return text_content
                    return text_content

            # If result is already a string that looks like JSON, parse it
            if isinstance(result, str) and result.strip().startswith("{"):
                try:
                    return json.loads(result)
                except json.JSONDecodeError:
                    pass

            # Return as-is if no parsing needed
            return result

        except Exception as e:
            logger.warning(f"[MCP_WRAPPER] Failed to parse response: {e}")
            return result


class IntegrationCatalogLoader:
    """
    Loads integration definitions from JSON files automatically.

    This eliminates the need for manual configuration!
    """

    # Base paths for integration files
    INTEGRATION_BASE_PATH = Path(__file__).parent.parent / "integrations"
    TOOLS_BASE_PATH = Path(__file__).parent

    def __init__(self):
        self._catalog_cache = {}

    def load_integration_catalog(self, integration_name: str) -> Optional[Dict[str, Any]]:
        """
        Load integration definition from JSON file.

        Args:
            integration_name: Integration name (e.g., "github")

        Returns:
            Integration definition dict or None if not found
        """
        if integration_name in self._catalog_cache:
            return self._catalog_cache[integration_name]

        # Prefer package-provided integrations (modulex-integrations entry points)
        from app.integrations.package_loader import discover_package_integrations
        package_integrations = discover_package_integrations()
        if integration_name in package_integrations:
            catalog = dict(package_integrations[integration_name])  # shallow copy is fine
            self._catalog_cache[integration_name] = catalog
            logger.info(f"Loaded integration catalog from package: {integration_name}")
            return catalog

        # Try different paths
        possible_paths = [
            self.INTEGRATION_BASE_PATH / "tools" / f"{integration_name}_integration.json",
            self.INTEGRATION_BASE_PATH / "llm_providers" / f"{integration_name}_integration.json",
        ]

        for path in possible_paths:
            if path.exists():
                try:
                    with open(path, 'r') as f:
                        catalog = json.load(f)
                        self._catalog_cache[integration_name] = catalog
                        logger.info(f"Loaded integration catalog: {integration_name}")
                        return catalog
                except Exception as e:
                    logger.error(f"Failed to load {path}: {e}")
                    continue

        logger.warning(f"Integration catalog not found: {integration_name}")
        return None

    def get_tool_module_path(self, integration_name: str) -> str:
        """
        Get the module path for tool functions.

        Args:
            integration_name: Integration name

        Returns:
            Module path (e.g., "app.tools.github.tools")
        """
        from app.integrations.package_loader import get_package_tool_module
        package_path = get_package_tool_module(integration_name)
        if package_path:
            return package_path
        return f"app.tools.{integration_name}.tools"

    def get_available_actions(self, integration_name: str) -> List[Dict[str, Any]]:
        """
        Get all available actions for an integration.

        Args:
            integration_name: Integration name

        Returns:
            List of action definitions
        """
        catalog = self.load_integration_catalog(integration_name)
        if not catalog:
            return []

        return catalog.get("actions", [])

    def action_to_function_name(self, action_name: str, integration_name: str) -> str:
        """
        Convert action name to function name.

        Args:
            action_name: Action name from catalog
            integration_name: Integration name

        Returns:
            Function name (matches the actual function name in tools.py)
        """
        # All function names now match their action names in JSON
        # No prefixing needed - direct mapping
        return action_name

        # Special cases
        if integration_name == "tavily":
            # Tavily functions are prefixed
            return f"tavily_{action_name}"

        # Default: use action name as-is
        return action_name


class AutoToolFactory:
    """
    Factory that automatically creates LangChain tools from integration catalog.

    NO MANUAL CONFIGURATION NEEDED!
    All tools are now @tool decorated with Pydantic schemas.

    Example:
        >>> factory = AutoToolFactory(db, org_id, user_id)
        >>> tools = await factory.create_tools_from_integrations(["github", "tavily"])
        >>> agent = create_agent(model, tools, name="assistant")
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
        Initialize factory.

        Args:
            db: Database session
            organization_id: Organization ID
            user_id: User ID
            composer_chat_id: Optional chat attribution for usage logging
                (assistant/composer direct execution). None for workflow runs.
        """
        self.db = db
        self.organization_id = organization_id
        self.user_id = user_id
        self.executor = ToolExecutor(
            db,
            organization_id,
            user_id,
            composer_chat_id=composer_chat_id,
            mcp_request_identity=mcp_request_identity,
        )
        self.catalog_loader = IntegrationCatalogLoader()

    async def create_tools_from_integrations(
        self,
        integration_names: List[str],
        specific_actions: Optional[Dict[str, List[str]]] = None
    ) -> List[BaseTool]:
        """
        Create LangChain tools from integration names automatically.

        Args:
            integration_names: List of integration names (e.g., ["github", "tavily"])
            specific_actions: Optional dict to filter specific actions
                             e.g., {"github": ["create_issue", "list_repositories"]}
                             If None, loads ALL actions

        Returns:
            List of LangChain tool instances ready for create_agent

        Example:
            >>> # Load ALL actions from GitHub and Tavily
            >>> tools = await factory.create_tools_from_integrations(["github", "tavily"])
            >>>
            >>> # Load specific actions only
            >>> tools = await factory.create_tools_from_integrations(
            ...     ["github"],
            ...     specific_actions={"github": ["create_issue", "list_repositories"]}
            ... )
        """
        tools = []

        for integration_name in integration_names:
            # Get available actions from catalog
            actions = self.catalog_loader.get_available_actions(integration_name)

            if not actions:
                logger.warning(f"No actions found for {integration_name}")
                continue

            # Filter specific actions if requested
            if specific_actions and integration_name in specific_actions:
                action_names = specific_actions[integration_name]
                actions = [a for a in actions if a["name"] in action_names]

            # Load tools for each action
            for action in actions:
                try:
                    tool = self._load_tool(integration_name, action, credential_id=None)
                    if tool:
                        tools.append(tool)
                        logger.info(f"Loaded tool: {integration_name}.{action['name']}")
                except Exception as e:
                    logger.error(
                        f"Failed to load tool {integration_name}.{action['name']}: {e}",
                        exc_info=True
                    )
                    continue

        return tools

    def _load_tool(
        self,
        integration_name: str,
        action: Dict[str, Any],
        credential_id: Optional[str] = None
    ) -> Optional[BaseTool]:
        """
        Load a LangChain @tool decorated function and wrap with credential resolution.

        Args:
            integration_name: Integration name
            action: Action definition from catalog
            credential_id: Optional specific credential ID to use

        Returns:
            LangChain BaseTool instance with credential wrapper or None if failed
        """
        action_name = action["name"]

        logger.info(
            f"[AUTO_LOADER] _load_tool called: integration={integration_name}, "
            f"action={action_name}, credential_id={credential_id}"
        )

        # Load tool function from module
        try:
            function_name = self.catalog_loader.action_to_function_name(
                action_name,
                integration_name
            )
            module_path = self.catalog_loader.get_tool_module_path(integration_name)
            module = importlib.import_module(module_path)

            # Get the @tool decorated function - it's already a BaseTool
            base_tool = getattr(module, function_name)

            logger.info(f"Successfully loaded @tool: {function_name}")

            # Wrap with credential-aware executor
            from app.tools.credential_wrapper import wrap_tool_with_credentials

            wrapped_tool = wrap_tool_with_credentials(
                tool=base_tool,
                integration_name=integration_name,
                service_name=action_name,
                executor=self.executor,
                credential_id=credential_id
            )

            logger.info(f"Wrapped tool with credentials: {integration_name}.{action_name}")
            return wrapped_tool

        except (ImportError, AttributeError) as e:
            logger.error(f"Could not load {module_path}.{function_name}: {e}")
            return None

    async def create_tools_from_definitions(
        self,
        tool_definitions: List[Dict[str, str]]
    ) -> List[BaseTool]:
        """
        Create LangChain tools from definitions list.

        Args:
            tool_definitions: List of {integration_name, service_name, credential_id (optional)} dicts

        Returns:
            List of LangChain tool instances

        Example:
            >>> tools = await factory.create_tools_from_definitions([
            ...     {"integration_name": "github", "service_name": "create_issue"},
            ...     {"integration_name": "github", "service_name": "list_repositories", "credential_id": "cred_123"},
            ...     {"integration_name": "tavily", "service_name": "web_search"},
            ...     {"integration_name": "mcp_server", "service_name": "create_issue", "credential_id": "mcp_cred_123"}
            ... ])
        """
        logger.info(f"[AUTO_LOADER] create_tools_from_definitions called with {len(tool_definitions)} definitions")

        tools = []

        for tool_def in tool_definitions:
            logger.info(f"[AUTO_LOADER] Processing tool_def: {tool_def}")

            integration_name = tool_def["integration_name"]
            service_name = tool_def["service_name"]
            credential_id = tool_def.get("credential_id")  # Optional

            logger.info(
                f"[AUTO_LOADER] Extracted: integration={integration_name}, "
                f"service={service_name}, credential_id={credential_id}"
            )

            # Handle MCP Server tools specially
            if integration_name == "mcp_server":
                try:
                    mcp_tools = await self._load_mcp_tools(
                        credential_id=credential_id,
                        service_name=service_name
                    )
                    tools.extend(mcp_tools)
                    logger.info(
                        f"Loaded {len(mcp_tools)} MCP tools from credential: {credential_id}"
                    )
                except Exception as e:
                    logger.error(
                        f"Failed to load MCP tools: {e}",
                        exc_info=True
                    )
                continue

            # Get action definition from catalog
            actions = self.catalog_loader.get_available_actions(integration_name)
            action = next((a for a in actions if a["name"] == service_name), None)

            if not action:
                logger.warning(f"Action not found: {integration_name}.{service_name}")
                continue

            try:
                # Load the @tool decorated function
                logger.info(
                    f"[AUTO_LOADER] Calling _load_tool with credential_id={credential_id}"
                )
                tool = self._load_tool(integration_name, action, credential_id)
                if tool:
                    tools.append(tool)
                    logger.info(f"Loaded tool: {integration_name}.{service_name}" +
                              (f" (credential: {credential_id})" if credential_id else ""))
            except Exception as e:
                logger.error(
                    f"Failed to load tool {integration_name}.{service_name}: {e}",
                    exc_info=True
                )
                continue

        return tools

    async def _load_mcp_tools(
        self,
        credential_id: Optional[str],
        service_name: Optional[str] = None
    ) -> List[BaseTool]:
        """
        Load tools from an MCP Server credential.

        This method:
        1. Gets the MCP credential from database
        2. Connects to the MCP server using langchain-mcp-adapters
        3. Returns LangChain tools from the MCP server

        Args:
            credential_id: MCP Server credential ID (required)
            service_name: Optional specific tool name to load (if None, loads all)

        Returns:
            List of LangChain tools from the MCP server
        """
        if not credential_id:
            logger.warning("[MCP_LOADER] No credential_id provided for MCP server")
            return []

        try:
            from langchain_mcp_adapters.client import MultiServerMCPClient
            from app.core.encryption import decrypt_credential_data
            from app.models.credential import OrganizationIntegrationCredential
            from sqlalchemy import select
            import uuid

            # Get credential from database — scoped to THIS factory's organization.
            # Without the organization_id predicate a workflow node could reference
            # another tenant's mcp_server credential_id and connect to their MCP
            # server with their decrypted secrets (cross-tenant IDOR). A foreign or
            # unknown id resolves to None below.
            result = await self.db.execute(
                select(OrganizationIntegrationCredential).where(
                    OrganizationIntegrationCredential.credential_id == uuid.UUID(credential_id),
                    OrganizationIntegrationCredential.organization_id == uuid.UUID(self.organization_id)
                )
            )
            credential = result.scalar_one_or_none()

            if not credential:
                logger.error(f"[MCP_LOADER] Credential not found: {credential_id}")
                return []

            if credential.integration_name != "mcp_server":
                logger.error(
                    f"[MCP_LOADER] Credential is not MCP server: "
                    f"{credential.integration_name}"
                )
                return []

            # Decrypt auth data. Derive the key from the caller's organization
            # (guaranteed == credential.organization_id by the org-scoped query
            # above) rather than the fetched row's own org, matching
            # CredentialResolutionService and never trusting the row for scope.
            auth_data = decrypt_credential_data(
                organization_id=self.organization_id,
                credential_id=credential.credential_id,
                encrypted_data=credential.encrypted_auth_data
            )

            # Get headers, server URL, and transport type from auth_data
            headers = auth_data.get("headers")
            server_url = auth_data["server_url"]
            transport_type = auth_data.get("transport_type", "streamable_http")

            # Ensure headers is a proper dict (not a string)
            if headers:
                if isinstance(headers, str):
                    import json
                    try:
                        headers = json.loads(headers)
                    except json.JSONDecodeError:
                        logger.warning(
                            f"[MCP_LOADER] Headers is string but not valid JSON"
                        )
                        headers = None

            # Build server config
            from app.services.http_egress import mcp_connection
            server_config = mcp_connection(server_url, transport_type)

            if headers and isinstance(headers, dict):
                server_config["headers"] = dict(headers)
                logger.info(
                    f"[MCP_LOADER] Headers configured: {list(headers.keys())}"
                )

            logger.info("Connecting to MCP server")

            client = MultiServerMCPClient({
                "mcp_server": server_config
            })

            mcp_tools = await client.get_tools()

            logger.info(f"[MCP_LOADER] Retrieved {len(mcp_tools)} tools from MCP server")

            # Filter by service_name if specified
            if service_name:
                mcp_tools = [t for t in mcp_tools if t.name == service_name]
                logger.info(
                    f"[MCP_LOADER] Filtered to {len(mcp_tools)} tools "
                    f"matching: {service_name}"
                )

            # Wrap MCP tools to parse JSON responses
            wrapped_tools = [MCPToolWrapper(tool) for tool in mcp_tools]
            logger.info(
                f"[MCP_LOADER] Wrapped {len(wrapped_tools)} tools with JSON parser"
            )

            return wrapped_tools

        except ImportError:
            logger.error(
                "[MCP_LOADER] langchain-mcp-adapters not installed. "
                "Install with: pip install langchain-mcp-adapters"
            )
            return []
        except Exception as e:
            logger.error(f"[MCP_LOADER] Failed to load MCP tools: {e}", exc_info=True)
            return []


# ==================== Convenience Functions ====================

async def create_tools_auto(
    db: AsyncSession,
    organization_id: str,
    user_id: str,
    integration_names: List[str],
    specific_actions: Optional[Dict[str, List[str]]] = None
) -> List[BaseTool]:
    """
    Automatically create LangChain tools from integration names.

    NO MANUAL CONFIGURATION NEEDED - reads from integration JSON files!
    All tools are @tool decorated with Pydantic schemas.

    Args:
        db: Database session
        organization_id: Organization ID
        user_id: User ID
        integration_names: List of integration names
        specific_actions: Optional filter for specific actions

    Returns:
        List of LangChain tool instances ready for create_agent

    Example:
        >>> # Load ALL GitHub and Tavily tools
        >>> tools = await create_tools_auto(db, org_id, user_id, ["github", "tavily"])
        >>>
        >>> # Load specific tools only
        >>> tools = await create_tools_auto(
        ...     db, org_id, user_id,
        ...     ["github"],
        ...     specific_actions={"github": ["create_issue", "list_repositories"]}
        ... )
        >>>
        >>> agent = create_agent(model, tools, name="assistant")
    """
    factory = AutoToolFactory(db, organization_id, user_id)
    return await factory.create_tools_from_integrations(
        integration_names=integration_names,
        specific_actions=specific_actions
    )


async def create_tools_from_db_list(
    db: AsyncSession,
    organization_id: str,
    user_id: str,
    tool_definitions: List[Dict[str, str]],
    composer_chat_id: Optional[str] = None,
    mcp_request_identity: Any = None,
) -> List[BaseTool]:
    """
    Create LangChain tools from database tool list.

    Args:
        db: Database session
        organization_id: Organization ID
        user_id: User ID
        tool_definitions: List from database with integration_name and service_name

    Returns:
        List of LangChain tool instances

    Example:
        >>> # From database
        >>> user_tools = [
        ...     {"integration_name": "github", "service_name": "create_issue"},
        ...     {"integration_name": "tavily", "service_name": "web_search"}
        ... ]
        >>> tools = await create_tools_from_db_list(db, org_id, user_id, user_tools)
        >>> agent = create_agent(model, tools, name="assistant")
    """
    logger.info(f"[create_tools_from_db_list] Received tool_definitions: {tool_definitions}")

    factory = AutoToolFactory(
        db,
        organization_id,
        user_id,
        composer_chat_id=composer_chat_id,
        mcp_request_identity=mcp_request_identity,
    )
    return await factory.create_tools_from_definitions(tool_definitions)


async def get_available_integrations() -> List[str]:
    """
    Get list of available integrations.

    Returns:
        List of integration names
    """
    from app.integrations.package_loader import discover_package_integrations
    loader = IntegrationCatalogLoader()
    integration_files = list(loader.INTEGRATION_BASE_PATH.glob("**/*_integration.json"))
    names: set[str] = set()
    for file_path in integration_files:
        names.add(file_path.stem.replace("_integration", ""))
    names.update(discover_package_integrations().keys())
    return sorted(names)


async def get_available_actions(integration_name: str) -> List[Dict[str, Any]]:
    """
    Get available actions for an integration.

    Args:
        integration_name: Integration name

    Returns:
        List of action definitions

    Example:
        >>> actions = await get_available_actions("github")
        >>> for action in actions:
        ...     print(f"{action['name']}: {action['description']}")
    """
    loader = IntegrationCatalogLoader()
    return loader.get_available_actions(integration_name)
