import { describe, expect, test } from 'bun:test'

import type { McpBuiltinTool, McpKey, McpServer, McpWorkflowTool } from '@/types/mcp-publishing'
import {
  coalesceBuiltinTools,
  getMcpKeyViewStatus,
  getMcpServerViewStatus,
  getMcpWorkflowToolViewStatus,
} from './status'

const key = (overrides: Partial<McpKey> = {}): McpKey => ({
  id: 'key-1',
  name: 'Primary',
  key_hint: 'abcd1234',
  rate_limit_per_minute: 60,
  not_before: '2026-07-01T00:00:00.000Z',
  expires_at: '2026-10-01T00:00:00.000Z',
  created_at: '2026-07-01T00:00:00.000Z',
  revoked_at: null,
  scheduled_revocation_at: null,
  ...overrides,
})

const tool = (overrides: Partial<McpWorkflowTool> = {}): McpWorkflowTool => ({
  id: 'tool-1',
  workflow_id: 'workflow-1',
  source_deployment_id: 'deployment-1',
  external_name: 'published_workflow',
  description: null,
  input_schema: { type: 'object', properties: {} },
  sync_status: 'current',
  sync_error_code: null,
  workflow_name: 'Workflow',
  source_deployment_version: '1',
  managed_by_scope: false,
  timeout_seconds: 120,
  archived_at: null,
  created_at: '2026-07-01T00:00:00.000Z',
  updated_at: '2026-07-01T00:00:00.000Z',
  ...overrides,
})

const server = (status: McpServer['status']): McpServer => ({
  id: 'server-1',
  organization_id: 'org-1',
  name: 'Production',
  description: null,
  status,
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
  created_at: '2026-07-01T00:00:00.000Z',
  updated_at: '2026-07-01T00:00:00.000Z',
})

describe('MCP publishing status derivation', () => {
  const now = new Date('2026-07-22T12:00:00.000Z')

  test('derives every key lifecycle state in precedence order', () => {
    expect(getMcpKeyViewStatus(key({ revoked_at: '2026-07-20T00:00:00Z' }), now).status).toBe('revoked')
    expect(getMcpKeyViewStatus(key({ expires_at: '2026-07-20T00:00:00Z' }), now).status).toBe('expired')
    expect(getMcpKeyViewStatus(key({ scheduled_revocation_at: '2026-07-20T00:00:00Z' }), now).status).toBe('inactive')
    expect(getMcpKeyViewStatus(key({ scheduled_revocation_at: '2026-07-23T00:00:00Z' }), now).status).toBe('rotating')
    expect(getMcpKeyViewStatus(key({ not_before: '2026-07-23T00:00:00Z' }), now).status).toBe('not-active-yet')
    expect(getMcpKeyViewStatus(key(), now).status).toBe('active')
  })

  test('derives current, stale, invalid, archived, and transient deleted tools', () => {
    expect(getMcpWorkflowToolViewStatus(tool()).status).toBe('active')
    expect(getMcpWorkflowToolViewStatus(tool({ sync_status: 'stale' })).status).toBe('stale')
    expect(getMcpWorkflowToolViewStatus(tool({ sync_status: 'invalid' })).status).toBe('invalid')
    expect(getMcpWorkflowToolViewStatus(tool({ archived_at: '2026-07-20T00:00:00Z' })).status).toBe('archived')
    expect(getMcpWorkflowToolViewStatus(tool(), true).status).toBe('deleted')
  })

  test('derives active, revoked, and transient deleted server states', () => {
    expect(getMcpServerViewStatus(server('active'))).toEqual({
      status: 'active',
      label: 'Active',
      kind: 'success',
    })
    expect(getMcpServerViewStatus(server('revoked'))).toEqual({
      status: 'revoked',
      label: 'Revoked',
      kind: 'warning',
    })
    expect(getMcpServerViewStatus(server('deleted'))).toEqual({
      status: 'deleted',
      label: 'Deleted',
      kind: 'archived',
    })
  })

  test('coalesces built-in history by name using the newest row', () => {
    const rows: McpBuiltinTool[] = [
      {
        id: 'old',
        tool_name: 'files_list',
        enabled: false,
        created_at: '2026-07-01T00:00:00Z',
        updated_at: '2026-07-01T00:00:00Z',
      },
      {
        id: 'new',
        tool_name: 'files_list',
        enabled: true,
        created_at: '2026-07-02T00:00:00Z',
        updated_at: '2026-07-02T00:00:00Z',
      },
    ]

    expect(coalesceBuiltinTools(rows)).toEqual([rows[1]])
  })
})
