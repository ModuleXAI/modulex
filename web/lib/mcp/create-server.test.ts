import { describe, expect, test } from 'bun:test'

import type { CreateMcpServerResponse } from '@/types/mcp-publishing'
import {
  buildCreateMcpServerRequest,
  createInitialMcpServerDraft,
  recoverAmbiguousMcpServerCreation,
  validateMcpCreateScope,
} from './create-server'

const response: CreateMcpServerResponse = {
  server: {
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
  },
  initial_key: {
    id: 'key-1',
    name: 'Initial',
    key_hint: 'abcd1234',
    key: 'mx_mcp_secret',
    rate_limit_per_minute: 180,
    not_before: '2026-07-22T00:00:00Z',
    expires_at: '2026-10-20T00:00:00Z',
    created_at: '2026-07-22T00:00:00Z',
    revoked_at: null,
    scheduled_revocation_at: null,
  },
  publication_summary: {
    publication_status: 'healthy',
    current: 0,
    invalid: 0,
    archived: 0,
    unmaterialized: 0,
  },
}

describe('MCP transactional server creation', () => {
  test('serializes the exact General defaults', () => {
    const draft = {
      ...createInitialMcpServerDraft(),
      name: 'Production',
      description: 'External assistants',
    }

    expect(buildCreateMcpServerRequest(draft)).toEqual({
      name: 'Production',
      description: 'External assistants',
      access_mode: 'private',
      oauth_enabled: false,
      workflow_scope: 'all_deployed',
      workflow_tools: [],
      builtin_tools: [
        'workflows_list_available',
        'files_list',
        'files_get_content',
        'files_write_text',
        'files_append_text',
        'knowledge_list',
        'knowledge_search',
      ],
      initial_key_name: 'Primary client',
      rate_limit_per_minute: 180,
    })
  })

  test('serializes active Advanced values without losing optional mapping fields', () => {
    const draft = createInitialMcpServerDraft()
    draft.name = 'Selected workflows'
    draft.mode = 'advanced'
    draft.advanced.workflowScope = 'selected'
    draft.advanced.workflowTools = [{
      workflow_id: 'workflow-1',
      external_name: null,
      description_override: null,
      timeout_seconds: 120,
    }, {
      workflow_id: 'workflow-2',
      external_name: null,
      description_override: null,
      timeout_seconds: 120,
    }]
    draft.advanced.builtinTools = ['knowledge_search']
    draft.advanced.initialKeyName = '  Cursor  '
    draft.advanced.keyExpiryMode = 'custom'
    draft.advanced.keyExpiresOn = '2026-10-20'
    draft.advanced.rateLimitPerMinute = 240

    expect(
      buildCreateMcpServerRequest(
        draft,
        new Date('2026-07-22T12:00:00.000Z')
      )
    ).toMatchObject({
      workflow_scope: 'selected',
      workflow_tools: [{
        workflow_id: 'workflow-1',
        external_name: null,
        description_override: null,
        timeout_seconds: 120,
      }, {
        workflow_id: 'workflow-2',
        external_name: null,
        description_override: null,
        timeout_seconds: 120,
      }],
      builtin_tools: ['knowledge_search'],
      initial_key_name: 'Cursor',
      key_expires_at: '2026-10-20T23:59:59.999Z',
      rate_limit_per_minute: 240,
    })
  })

  test('forces an empty workflow array for Advanced all-deployed scope', () => {
    const draft = createInitialMcpServerDraft()
    draft.mode = 'advanced'
    draft.advanced.workflowScope = 'all_deployed'
    draft.advanced.workflowTools = [{ workflow_id: 'ignored' }]

    expect(buildCreateMcpServerRequest(draft).workflow_tools).toEqual([])
  })

  test('requires a date when Advanced uses custom expiration', () => {
    const draft = createInitialMcpServerDraft()
    draft.mode = 'advanced'
    draft.advanced.keyExpiryMode = 'custom'

    expect(() => buildCreateMcpServerRequest(draft)).toThrow(
      'Choose an expiration date.'
    )
  })

  test('requires explicit acknowledgement for all-deployed scope', () => {
    const draft = createInitialMcpServerDraft()

    expect(validateMcpCreateScope(draft)).toBe(
      'Acknowledge that existing keys will gain access to workflows deployed in the future.'
    )

    draft.allDeployedAcknowledged = true
    expect(validateMcpCreateScope(draft)).toBeNull()
  })

  test('requires at least one workflow for selected scope', () => {
    const draft = createInitialMcpServerDraft()
    draft.mode = 'advanced'
    draft.advanced.workflowScope = 'selected'

    expect(validateMcpCreateScope(draft)).toBe(
      'Select at least one eligible deployed workflow.'
    )

    draft.advanced.workflowTools = [{
      workflow_id: 'workflow-1',
      external_name: null,
      description_override: null,
      timeout_seconds: 120,
    }]
    expect(validateMcpCreateScope(draft)).toBeNull()
  })

  test('reserves selected workflow capacity for enabled built-in tools', () => {
    const draft = createInitialMcpServerDraft()
    draft.mode = 'advanced'
    draft.advanced.workflowScope = 'selected'
    draft.advanced.workflowTools = Array.from({ length: 94 }, (_, index) => ({
      workflow_id: `workflow-${index}`,
      external_name: null,
      description_override: null,
      timeout_seconds: 120,
    }))

    expect(validateMcpCreateScope(draft)).toBe(
      'Select no more than 93 deployed workflows with the current built-in tools.'
    )

    draft.advanced.builtinTools = []
    expect(validateMcpCreateScope(draft)).toBeNull()

    draft.advanced.workflowTools.push({
      workflow_id: 'workflow-94',
      external_name: null,
      description_override: null,
      timeout_seconds: 120,
    })
    expect(validateMcpCreateScope(draft)).toBeNull()

    draft.advanced.workflowTools.push(
      ...Array.from({ length: 6 }, (_, index) => ({
        workflow_id: `workflow-${index + 95}`,
        external_name: null,
        description_override: null,
        timeout_seconds: 120,
      }))
    )
    expect(validateMcpCreateScope(draft)).toBe(
      'Select no more than 100 deployed workflows with the current built-in tools.'
    )
  })

  test('recovers an ambiguous server create by exact case-insensitive name', async () => {
    const recovered = await recoverAmbiguousMcpServerCreation({
      organizationId: 'org-1',
      serverName: 'production',
      initialKeyName: 'Initial',
      api: {
        listServers: async () => ({ servers: [response.server] }),
        listKeys: async () => ({ keys: [{ ...response.initial_key, key: undefined! }] }),
      },
    })

    expect(recovered).toMatchObject({
      status: 'recovered',
      server: response.server,
      unusableInitialKey: { id: 'key-1', name: 'Initial' },
    })
  })
})
