interface McpClientConfigInput {
  serveUrl: string
  oneTimeKey?: string
}

export interface McpClientConfigs {
  claudeCode: string
  claudeEnvironment: string
  cursor: string
  codex: string
  codexEnvironment: string
  genericHttp: string
  genericBearer: string
}

export function createMcpClientConfigs({
  serveUrl,
  oneTimeKey,
}: McpClientConfigInput): McpClientConfigs {
  const shellKey = oneTimeKey ?? 'ONE_TIME_MX_MCP_KEY'

  return {
    claudeCode: JSON.stringify(
      {
        mcpServers: {
          modulex: {
            type: 'http',
            url: serveUrl,
            headers: { 'X-API-Key': '${MODULEX_MCP_KEY}' },
          },
        },
      },
      null,
      2
    ),
    claudeEnvironment: `export MODULEX_MCP_KEY='${shellKey}'`,
    cursor: JSON.stringify(
      {
        mcpServers: {
          modulex: {
            url: serveUrl,
            headers: { 'X-API-Key': oneTimeKey ?? 'MODULEX_MCP_KEY' },
          },
        },
      },
      null,
      2
    ),
    codex: `[mcp_servers.modulex]\nurl = ${JSON.stringify(serveUrl)}\nenv_http_headers = { "X-API-Key" = "MODULEX_MCP_KEY" }\ntool_timeout_sec = 180`,
    codexEnvironment: `export MODULEX_MCP_KEY='${shellKey}'`,
    genericHttp: JSON.stringify(
      {
        transport: 'streamable-http',
        url: serveUrl,
        headers: { 'X-API-Key': oneTimeKey ?? 'ONE_TIME_MX_MCP_KEY' },
      },
      null,
      2
    ),
    genericBearer: `Authorization: Bearer ${oneTimeKey ?? 'ONE_TIME_MX_MCP_KEY'}`,
  }
}
