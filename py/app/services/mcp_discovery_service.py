"""
MCP Discovery Service

Handles discovery of tools from external MCP (Model Context Protocol) servers.
This service connects to MCP servers and retrieves their available tools,
which are then stored in credentials_metadata for use in workflows.

Author: ModuleX Team
Date: 2025-01-10
"""

import logging
from typing import Dict, Any, Optional
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


class MCPDiscoveryError(Exception):
    """Base exception for MCP discovery errors"""
    pass


class MCPConnectionError(MCPDiscoveryError):
    """Raised when connection to MCP server fails"""
    pass


class MCPTimeoutError(MCPDiscoveryError):
    """Raised when MCP server connection times out"""
    pass


class MCPDiscoveryService:
    """
    Service for discovering tools from external MCP servers.

    This service:
    1. Connects to MCP servers using langchain-mcp-adapters
    2. Retrieves available tools, resources, and prompts
    3. Returns structured metadata for storage in credentials_metadata

    Usage:
        service = MCPDiscoveryService()

        # Discover tools from an MCP server
        metadata = await service.discover_tools(
            server_url="https://my-mcp-server.com/sse",
            headers={"Authorization": "Bearer xxx"}
        )
    """

    def __init__(self, timeout_seconds: int = 30):
        """
        Initialize MCP Discovery Service.

        Args:
            timeout_seconds: Timeout for MCP server connections
        """
        self.timeout_seconds = timeout_seconds

    async def discover_tools(
        self,
        server_url: str,
        headers: Optional[Dict[str, str]] = None,
        server_name: Optional[str] = None,
        transport_type: str = "streamable_http"
    ) -> Dict[str, Any]:
        """
        Discover tools from an MCP server.

        Args:
            server_url: URL of the MCP server endpoint
            headers: Optional headers for authentication
            server_name: Optional name for the server (used in logs)
            transport_type: MCP transport type ('sse' or 'streamable_http'). Default: 'sse'

        Returns:
            Dictionary containing discovered tools and server info:
            {
                "discovered_at": "2025-01-10T...",
                "last_refreshed_at": "2025-01-10T...",
                "refresh_count": 0,
                "server_info": {
                    "name": "...",
                    "version": "...",
                    "protocol_version": "..."
                },
                "tools": [...],
                "resources": [...],
                "prompts": [...]
            }

        Raises:
            MCPConnectionError: If connection fails
            MCPTimeoutError: If connection times out
            MCPDiscoveryError: For other discovery errors
        """
        try:
            from langchain_mcp_adapters.client import MultiServerMCPClient
        except ImportError:
            raise MCPDiscoveryError(
                "langchain-mcp-adapters package not installed. "
                "Install with: pip install langchain-mcp-adapters"
            )

        # MCP endpoints often include credentials in their path or query.
        # The complete URL belongs only in the encrypted credential.
        from urllib.parse import urlsplit
        try:
            parsed = urlsplit(server_url)
            if not parsed.hostname or parsed.username is not None or parsed.password is not None:
                raise ValueError()
            safe_url = f"{parsed.scheme}://{parsed.netloc}"
        except ValueError:
            raise MCPDiscoveryError("Use an MCP URL without embedded login details.") from None
        logger.info("Connecting to MCP server")

        try:
            # Build server configuration
            from app.services.http_egress import mcp_connection
            server_config = mcp_connection(server_url, transport_type)

            # Add headers if provided - ensure it's a proper dict
            if headers:
                # Ensure headers is a dict (not a string or other format)
                if isinstance(headers, str):
                    import json
                    try:
                        headers = json.loads(headers)
                    except json.JSONDecodeError:
                        logger.warning(
                            f"[MCP_DISCOVERY] Headers is a string but not valid JSON (length={len(headers)}); ignoring headers"
                        )
                        headers = {}

                if isinstance(headers, dict) and headers:
                    # Convert to dict to ensure proper format for httpx
                    server_config["headers"] = dict(headers)
                    logger.info(
                        f"[MCP_DISCOVERY] Headers configured: {list(headers.keys())}"
                    )

            logger.info(f"[MCP_DISCOVERY] Server config: transport={transport_type}")

            # Create MCP client
            client = MultiServerMCPClient({
                "discovery_server": server_config
            })

            # Get tools from MCP server
            logger.info("[MCP_DISCOVERY] Fetching tools from MCP server...")
            tools = await client.get_tools()

            logger.info(f"[MCP_DISCOVERY] Discovered {len(tools)} tools")

            # Convert LangChain tools to our metadata format
            tools_metadata = []
            for tool in tools:
                tool_info = {
                    "name": tool.name,
                    "description": tool.description or "",
                }

                # Extract input schema - handle multiple possible formats
                input_schema = {}

                # Try args_schema first (most common)
                if hasattr(tool, 'args_schema') and tool.args_schema:
                    args_schema = tool.args_schema
                    # Check if it's already a dict (JSON Schema)
                    if isinstance(args_schema, dict):
                        input_schema = args_schema
                    # Check if it's a Pydantic model class
                    elif hasattr(args_schema, 'schema'):
                        try:
                            input_schema = args_schema.schema()
                        except Exception:
                            pass
                    # Check if it's a Pydantic model instance
                    elif hasattr(args_schema, 'model_json_schema'):
                        try:
                            input_schema = args_schema.model_json_schema()
                        except Exception:
                            pass

                # Try tool.args if args_schema didn't work
                if not input_schema and hasattr(tool, 'args') and tool.args:
                    if isinstance(tool.args, dict):
                        input_schema = {
                            "type": "object",
                            "properties": tool.args
                        }

                # Try tool.tool_call_schema (some MCP tools have this)
                if not input_schema and hasattr(tool, 'tool_call_schema'):
                    if isinstance(tool.tool_call_schema, dict):
                        input_schema = tool.tool_call_schema

                # Log what we found for debugging
                if input_schema:
                    prop_count = len(input_schema.get("properties", {}))
                    logger.debug(
                        f"[MCP_DISCOVERY] {tool.name}: Found schema with "
                        f"{prop_count} properties"
                    )
                else:
                    # Log available attributes for debugging
                    attrs = [a for a in dir(tool) if not a.startswith('_')]
                    logger.warning(
                        f"[MCP_DISCOVERY] {tool.name}: No schema found. "
                        f"Available attrs: {attrs[:10]}"
                    )

                tool_info["input_schema"] = input_schema
                tools_metadata.append(tool_info)

            # Build metadata response
            now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            metadata = {
                "discovered_at": now,
                "last_refreshed_at": now,
                "refresh_count": 0,
                "server_info": {
                    "name": server_name or parsed.hostname,
                    "version": "unknown",
                    "protocol_version": "2024-11-05",
                    "url": safe_url,
                    "transport_type": transport_type
                },
                "tools": tools_metadata,
                "resources": [],
                "prompts": [],
                "tool_count": len(tools_metadata)
            }

            logger.info("MCP tool discovery complete")
            return metadata
        except ConnectionError:
            raise MCPConnectionError("The MCP server connection failed.") from None
        except TimeoutError:
            raise MCPTimeoutError("The MCP server connection timed out.") from None
        except Exception:
            raise MCPDiscoveryError("Could not discover MCP tools.") from None

    async def refresh_discovery(
        self,
        server_url: str,
        headers: Optional[Dict[str, str]],
        existing_metadata: Dict[str, Any],
        transport_type: str = "streamable_http"
    ) -> Dict[str, Any]:
        """
        Refresh tool discovery for an existing MCP server credential.

        Args:
            server_url: URL of the MCP server
            headers: Authentication headers
            existing_metadata: Current credentials_metadata
            transport_type: MCP transport type. Default: 'sse'

        Returns:
            Updated metadata with new tools and refresh timestamp
        """
        # Get transport type from existing metadata if available
        saved_transport = existing_metadata.get("server_info", {}).get("transport_type")
        if saved_transport:
            transport_type = saved_transport

        # Discover new tools
        new_metadata = await self.discover_tools(
            server_url=server_url,
            headers=headers,
            server_name=existing_metadata.get("server_info", {}).get("name"),
            transport_type=transport_type
        )

        # Preserve original discovery time
        new_metadata["discovered_at"] = existing_metadata.get(
            "discovered_at",
            new_metadata["discovered_at"]
        )

        # Increment refresh count
        new_metadata["refresh_count"] = existing_metadata.get("refresh_count", 0) + 1

        # Calculate changes
        old_tools = {t["name"] for t in existing_metadata.get("tools", [])}
        new_tools = {t["name"] for t in new_metadata.get("tools", [])}

        changes = {
            "added": list(new_tools - old_tools),
            "removed": list(old_tools - new_tools),
            "total_before": len(old_tools),
            "total_after": len(new_tools)
        }

        new_metadata["last_refresh_changes"] = changes

        logger.info(
            f"[MCP_DISCOVERY] Refresh complete. "
            f"Added: {len(changes['added'])}, "
            f"Removed: {len(changes['removed'])}, "
            f"Total: {changes['total_after']}"
        )

        return new_metadata

# Convenience function for quick discovery
async def discover_mcp_tools(
    server_url: str,
    headers: Optional[Dict[str, str]] = None,
    transport_type: str = "streamable_http"
) -> Dict[str, Any]:
    """
    Convenience function to discover tools from an MCP server.

    Args:
        server_url: URL of the MCP server
        headers: Optional authentication headers
        transport_type: MCP transport type ('sse' or 'streamable_http'). Default: 'sse'

    Returns:
        Metadata dictionary with discovered tools
    """
    service = MCPDiscoveryService()
    return await service.discover_tools(
        server_url=server_url,
        headers=headers,
        transport_type=transport_type
    )
