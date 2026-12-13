import { describe, expect, test } from 'bun:test'

import type { McpServer, OneTimeMcpKey } from '@/types/mcp-publishing'
import {
  canRevealMcpSecret,
  createInitialMcpSettingsState,
  mcpSettingsReducer,
} from './settings-state'

const server: McpServer = {
  id: 'server-1',
  organization_id: 'org-1',
  name: 'Production',
  description: null,
  status: 'active',
  access_mode: 'private',
  oauth_enabled: false,
  workflow_scope: 'selected',
  publication_status: 'healthy',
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

const key: OneTimeMcpKey = {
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

describe('MCP Settings local state machine', () => {
  test('moves among list, create, detail, and one-time secret views', () => {
    let state = createInitialMcpSettingsState('org-1')
    state = mcpSettingsReducer(state, { type: 'START_CREATE' })
    expect(state.view).toEqual({ type: 'create', step: 1 })
    state = mcpSettingsReducer(state, { type: 'SET_CREATE_STEP', step: 2 })
    expect(state.view).toEqual({ type: 'create', step: 2 })

    state = mcpSettingsReducer(state, { type: 'OPEN_DETAIL', serverId: 'server-1' })
    expect(state.view).toEqual({ type: 'detail', serverId: 'server-1', section: 'overview' })

    state = mcpSettingsReducer(state, {
      type: 'SHOW_CREATED_SECRET',
      server,
      key,
    })
    expect(state.view.type).toBe('secret')
    expect(state.view.type === 'secret' ? state.view.key.key : null).toBe('mx_mcp_secret')

    state = mcpSettingsReducer(state, { type: 'RETURN_TO_LIST' })
    expect(state.view).toEqual({ type: 'list' })
  })

  test('clears plaintext and prior-organization views immediately on organization change', () => {
    let state = createInitialMcpSettingsState('org-1')
    state = mcpSettingsReducer(state, {
      type: 'SHOW_CREATED_SECRET',
      server,
      key,
    })

    state = mcpSettingsReducer(state, { type: 'ORGANIZATION_CHANGED', organizationId: 'org-2' })

    expect(state.organizationId).toBe('org-2')
    expect(state.view).toEqual({ type: 'list' })
    expect(state.secretDiscardedByOrganizationChange).toBe(true)
    expect(JSON.stringify(state)).not.toContain('mx_mcp_secret')
  })

  test('reveals a plaintext result only in its originating organization', () => {
    expect(canRevealMcpSecret('org-1', 'org-1')).toBe(true)
    expect(canRevealMcpSecret('org-1', 'org-2')).toBe(false)
    expect(canRevealMcpSecret('org-1', null)).toBe(false)
  })
})
