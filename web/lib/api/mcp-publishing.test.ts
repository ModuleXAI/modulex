// Modified for the self-hosted version of ModuleX.
import { afterEach, describe, expect, test } from 'bun:test'

import {
  archiveMcpWorkflowTool,
  attachMcpWorkflow,
  createMcpKey,
  createMcpServer,
  deleteMcpServer,
  deleteMcpWorkflowTool,
  disableMcpBuiltinTool,
  enableMcpBuiltinTool,
  getMcpServer,
  listMcpWorkflowCandidates,
  listMcpBuiltinTools,
  listMcpKeys,
  listMcpServers,
  listMcpWorkflowTools,
  parseMcpApiError,
  reactivateMcpServer,
  reconcileMcpWorkflowTools,
  restoreMcpWorkflowTool,
  revokeMcpKey,
  revokeMcpServer,
  rotateMcpKey,
  synchronizeMcpWorkflowTool,
  updateMcpServer,
} from './mcp-publishing'

const originalFetch = globalThis.fetch
type FetchCall = { input: string; init?: RequestInit }

function responseBody(body: unknown, status = 200, headers?: HeadersInit) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', ...headers },
  })
}

const server = {
  id: 'server-1',
  organization_id: 'org-1',
  name: 'Production',
  description: null,
  status: 'active' as const,
  access_mode: 'private' as const,
  oauth_enabled: false,
  workflow_scope: 'selected' as const,
  publication_status: 'healthy' as const,
  workflow_tool_counts: {
    current: 0,
    invalid: 0,
    archived: 0,
    unmaterialized: 0,
  },
  workflow_scope_issues: [],
  version: 1,
  serve_url: 'https://api.example/mcp/serve/server-1',
  created_at: '2026-07-22T00:00:00Z',
  updated_at: '2026-07-22T00:00:00Z',
}

const oneTimeKey = {
  id: 'key-1',
  name: 'Initial',
  key_hint: 'abcd1234',
  key: 'mx_mcp_secret',
  rate_limit_per_minute: 60,
  not_before: '2026-07-22T00:00:00Z',
  expires_at: '2026-10-20T00:00:00Z',
  created_at: '2026-07-22T00:00:00Z',
  revoked_at: null,
  scheduled_revocation_at: null,
}

afterEach(() => {
  globalThis.fetch = originalFetch
})

describe('MCP publishing API', () => {
  test('sends local session and organization headers to the exact management paths', async () => {
    const calls: FetchCall[] = []
    globalThis.fetch = (async (input: string | URL | Request, init?: RequestInit) => {
      if (String(input) === '/backend/local/token') return responseBody({ token: 'test-session' })
      calls.push({ input: String(input), init })
      if (String(input).endsWith('/mcp/servers?limit=50')) {
        return responseBody({ servers: [server] })
      }
      if (String(input).endsWith('/builtin-tools/files_list')) {
        return responseBody({
          id: 'builtin-1',
          tool_name: 'files_list',
          enabled: true,
          created_at: '2026-07-22T00:00:00Z',
          updated_at: '2026-07-22T00:00:00Z',
        })
      }
      return responseBody({ server, initial_key: oneTimeKey }, 201)
    }) as typeof fetch

    await listMcpServers('org-1')
    await createMcpServer('org-1', {
      name: 'Production',
      access_mode: 'private',
      oauth_enabled: false,
      initial_key_name: 'Initial',
      rate_limit_per_minute: 180,
      builtin_tools: ['files_list'],
      workflow_scope: 'all_deployed',
      workflow_tools: [],
    })
    await enableMcpBuiltinTool('org-1', 'server-1', 'files_list')

    expect(calls.map(call => [call.input, call.init?.method])).toEqual([
      [window.location.origin + '/backend/mcp/servers?limit=50', 'GET'],
      [window.location.origin + '/backend/mcp/servers', 'POST'],
      [window.location.origin + '/backend/mcp/servers/server-1/builtin-tools/files_list', 'PUT'],
    ])
    for (const call of calls) {
      const headers = new Headers(call.init?.headers)
      expect(headers.get('Authorization')).toBe('Bearer test-session')
      expect(headers.get('X-Organization-ID')).toBe('org-1')
      expect([...headers.values()].join(' ')).not.toContain('mx_mcp_')
    }
    expect(JSON.parse(String(calls[1].init?.body))).toEqual({
      name: 'Production',
      access_mode: 'private',
      oauth_enabled: false,
      initial_key_name: 'Initial',
      rate_limit_per_minute: 180,
      builtin_tools: ['files_list'],
      workflow_scope: 'all_deployed',
      workflow_tools: [],
    })
  })

  test('returns rotation plaintext only to the direct caller', async () => {
    globalThis.fetch = (async () => responseBody(oneTimeKey)) as typeof fetch

    const result = await rotateMcpKey('org-1', 'server-1', 'key-1', {
      grace_hours: 6,
    })

    expect(result.key).toBe('mx_mcp_secret')
  })

  test('uses only the implemented methods, paths, and request fields', async () => {
    const calls: FetchCall[] = []
    globalThis.fetch = (async (input: string | URL | Request, init?: RequestInit) => {
      if (String(input) === '/backend/local/token') return responseBody({ token: 'test-session' })
      calls.push({ input: String(input), init })
      return responseBody({})
    }) as typeof fetch

    await getMcpServer('org-1', 'server-1')
    await updateMcpServer('org-1', 'server-1', {
      expected_version: 3,
      name: 'Renamed',
      description: null,
    })
    await revokeMcpServer('org-1', 'server-1')
    await reactivateMcpServer('org-1', 'server-1')
    await deleteMcpServer('org-1', 'server-1')
    await listMcpKeys('org-1', 'server-1')
    await createMcpKey('org-1', 'server-1', {
      name: 'Secondary',
      rate_limit_per_minute: 90,
    })
    await rotateMcpKey('org-1', 'server-1', 'key-1', { grace_hours: 6 })
    await revokeMcpKey('org-1', 'server-1', 'key-1')
    await listMcpWorkflowTools('org-1', 'server-1', true)
    await listMcpWorkflowCandidates('org-1', { limit: 50 })
    await listMcpWorkflowCandidates('org-1', {
      limit: 50,
      cursor: 'next page/with symbols',
    })
    await reconcileMcpWorkflowTools('org-1', 'server-1', {
      expected_version: 7,
    })
    await attachMcpWorkflow('org-1', 'server-1', {
      workflow_id: 'workflow-1',
      timeout_seconds: 120,
    })
    await synchronizeMcpWorkflowTool('org-1', 'server-1', 'tool-1')
    await archiveMcpWorkflowTool('org-1', 'server-1', 'tool-1')
    await restoreMcpWorkflowTool('org-1', 'server-1', 'tool-1')
    await deleteMcpWorkflowTool('org-1', 'server-1', 'tool-1')
    await listMcpBuiltinTools('org-1', 'server-1')
    await disableMcpBuiltinTool('org-1', 'server-1', 'files_list')

    expect(calls.map(call => [call.input, call.init?.method])).toEqual([
      [window.location.origin + '/backend/mcp/servers/server-1', 'GET'],
      [window.location.origin + '/backend/mcp/servers/server-1', 'PATCH'],
      [window.location.origin + '/backend/mcp/servers/server-1/revoke', 'POST'],
      [window.location.origin + '/backend/mcp/servers/server-1/reactivate', 'POST'],
      [window.location.origin + '/backend/mcp/servers/server-1', 'DELETE'],
      [window.location.origin + '/backend/mcp/servers/server-1/keys', 'GET'],
      [window.location.origin + '/backend/mcp/servers/server-1/keys', 'POST'],
      [window.location.origin + '/backend/mcp/servers/server-1/keys/key-1/rotate', 'POST'],
      [window.location.origin + '/backend/mcp/servers/server-1/keys/key-1', 'DELETE'],
      [window.location.origin + '/backend/mcp/servers/server-1/workflow-tools?include_archived=true', 'GET'],
      [window.location.origin + '/backend/mcp/workflow-candidates?limit=50', 'GET'],
      [
        window.location.origin + '/backend/mcp/workflow-candidates?limit=50&cursor=next+page%2Fwith+symbols',
        'GET',
      ],
      [window.location.origin + '/backend/mcp/servers/server-1/workflow-tools/reconcile', 'POST'],
      [window.location.origin + '/backend/mcp/servers/server-1/workflow-tools', 'POST'],
      [window.location.origin + '/backend/mcp/servers/server-1/workflow-tools/tool-1/synchronize', 'POST'],
      [window.location.origin + '/backend/mcp/servers/server-1/workflow-tools/tool-1/archive', 'POST'],
      [window.location.origin + '/backend/mcp/servers/server-1/workflow-tools/tool-1/restore', 'POST'],
      [window.location.origin + '/backend/mcp/servers/server-1/workflow-tools/tool-1', 'DELETE'],
      [window.location.origin + '/backend/mcp/servers/server-1/builtin-tools', 'GET'],
      [window.location.origin + '/backend/mcp/servers/server-1/builtin-tools/files_list', 'DELETE'],
    ])
    expect(JSON.parse(String(calls[1].init?.body))).toEqual({
      expected_version: 3,
      name: 'Renamed',
      description: null,
    })
    expect(JSON.parse(String(calls[6].init?.body))).toEqual({
      name: 'Secondary',
      rate_limit_per_minute: 90,
    })
    expect(JSON.parse(String(calls[12].init?.body))).toEqual({
      expected_version: 7,
    })
    expect(JSON.parse(String(calls[13].init?.body))).toEqual({
      workflow_id: 'workflow-1',
      timeout_seconds: 120,
    })
  })
})

describe('parseMcpApiError', () => {
  test('parses structured, string, validation, rate, readiness, and empty errors', async () => {
    const structured = await parseMcpApiError(
      responseBody(
        { detail: { code: 'VERSION_CONFLICT', message: 'Version changed' } },
        409,
        { 'X-Correlation-ID': 'corr-1' }
      )
    )
    expect(structured).toMatchObject({
      status: 409,
      code: 'VERSION_CONFLICT',
      message: 'Version changed',
      correlationId: 'corr-1',
    })

    expect(
      await parseMcpApiError(responseBody({ detail: 'Not found' }, 404))
    ).toMatchObject({ status: 404, message: 'Not found' })

    expect(
      await parseMcpApiError(responseBody({ detail: 'Admin access required' }, 403))
    ).toMatchObject({ status: 403, message: 'Admin access required' })

    expect(
      await parseMcpApiError(responseBody({ detail: 'Description exceeds 4096 bytes' }, 413))
    ).toMatchObject({ status: 413, message: 'Description exceeds 4096 bytes' })

    expect(
      await parseMcpApiError(
        responseBody(
          { detail: [{ loc: ['body', 'name'], msg: 'Field required', type: 'missing' }] },
          422
        )
      )
    ).toMatchObject({ status: 422, message: 'name: Field required' })

    expect(
      await parseMcpApiError(
        responseBody({ detail: { code: 'PUBLICATION_BUSY', message: 'Busy' } }, 429, {
          'Retry-After': '12',
        })
      )
    ).toMatchObject({ status: 429, retryAfterSeconds: 12 })

    expect(
      await parseMcpApiError(new Response(null, { status: 503, headers: { 'Retry-After': '30' } }))
    ).toMatchObject({
      status: 503,
      message: 'ModuleX MCP is temporarily unavailable. Try again in a moment.',
      retryAfterSeconds: 30,
    })

    expect(await parseMcpApiError(new Response(null, { status: 401 }))).toMatchObject({
      status: 401,
      message: 'Your session expired. Sign in again to continue.',
    })

    expect(await parseMcpApiError(new Response(null, { status: 500 }))).toMatchObject({
      status: 500,
      message: 'MCP request failed (500).',
    })
  })
})
