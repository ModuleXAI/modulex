import { describe, expect, test } from 'bun:test'

import { createMcpClientConfigs } from './client-config'

describe('MCP client configuration', () => {
  const serveUrl = 'https://api.modulex.example/mcp/serve/server-123?kept=true'

  test('uses the backend URL verbatim and placeholders outside the secret view', () => {
    const configs = createMcpClientConfigs({ serveUrl })

    expect(configs.claudeCode).toContain(serveUrl)
    expect(configs.cursor).toContain(serveUrl)
    expect(configs.codex).toContain(serveUrl)
    expect(configs.genericHttp).toContain(serveUrl)
    expect(configs.claudeCode).toContain('${MODULEX_MCP_KEY}')
    expect(configs.codex).toContain('env_http_headers')
    expect(configs.codex).not.toContain('mx_mcp_')
    expect(Object.values(configs).join('\n')).not.toContain('organization_id')
  })

  test('includes a plaintext key only in explicitly secret-bearing output', () => {
    const configs = createMcpClientConfigs({
      serveUrl,
      oneTimeKey: 'mx_mcp_secret-value',
    })

    expect(configs.claudeCode).toContain('${MODULEX_MCP_KEY}')
    expect(configs.claudeCode).not.toContain('mx_mcp_secret-value')
    expect(configs.claudeEnvironment).toContain('mx_mcp_secret-value')
    expect(configs.cursor).toContain('mx_mcp_secret-value')
    expect(configs.genericHttp).toContain('mx_mcp_secret-value')
    expect(configs.codex).not.toContain('mx_mcp_secret-value')
    expect(configs.codexEnvironment).toContain('mx_mcp_secret-value')
  })
})
