import { describe, expect, test } from 'bun:test'
import { readFileSync } from 'node:fs'

import { mcpPublishingKeys } from './use-mcp-publishing-query'

describe('MCP publishing query keys', () => {
  test('includes the organization at every cache level', () => {
    expect(mcpPublishingKeys.all('org-1')).toEqual(['mcp-publishing', 'org-1'])
    expect(mcpPublishingKeys.servers('org-1')).toEqual([
      'mcp-publishing',
      'org-1',
      'servers',
    ])
    expect(mcpPublishingKeys.server('org-1', 'server-1')).toEqual([
      'mcp-publishing',
      'org-1',
      'server',
      'server-1',
    ])
    expect(mcpPublishingKeys.keys('org-1', 'server-1')).toEqual([
      'mcp-publishing',
      'org-1',
      'server',
      'server-1',
      'keys',
    ])
    expect(mcpPublishingKeys.workflowTools('org-1', 'server-1', true)).toEqual([
      'mcp-publishing',
      'org-1',
      'server',
      'server-1',
      'workflow-tools',
      true,
    ])
    expect(mcpPublishingKeys.builtinTools('org-1', 'server-1')).toEqual([
      'mcp-publishing',
      'org-1',
      'server',
      'server-1',
      'builtin-tools',
    ])
    expect(mcpPublishingKeys.workflowCandidates('org-1')).toEqual([
      'mcp-publishing',
      'org-1',
      'workflow-candidates',
    ])
  })

  test('never aliases different organizations', () => {
    expect(mcpPublishingKeys.server('org-1', 'server-1')).not.toEqual(
      mcpPublishingKeys.server('org-2', 'server-1')
    )
  })

  test('gates reads by tab, organization, and permission without persisting MCP data', () => {
    const source = readFileSync(new URL('./use-mcp-publishing-query.ts', import.meta.url), 'utf8')

    expect(source).toContain('useMcpServersQuery')
    expect(source).toContain('useMcpWorkflowCandidatesQuery')
    expect(source).toContain('Boolean(enabled && organizationId && canManage)')
    expect(source).toContain('staleTime: SERVER_LIST_STALE_TIME')
    expect(source).toContain('staleTime: SERVER_DETAIL_STALE_TIME')
    expect(
      source.match(/refetchOnWindowFocus: 'always'/g)
    ).toHaveLength(2)
    expect(source).toContain("refetchOnMount: 'always'")
    expect(source).toContain('useInfiniteQuery')
    expect(source).toContain('getNextPageParam')
    expect(source).not.toContain('setQueryData')
    expect(source).not.toContain('persist')
  })

  test('invalidates the exact server collections after mutations', () => {
    const source = readFileSync(new URL('./use-mcp-publishing-query.ts', import.meta.url), 'utf8')

    expect(source).toContain('invalidateServerCollections')
    expect(source).toContain('mcpPublishingKeys.servers(organizationId)')
    expect(source).toContain('mcpPublishingKeys.server(organizationId, serverId)')
    expect(source).toContain('mcpPublishingKeys.keys(organizationId, serverId)')
    expect(source).toContain('mcpPublishingKeys.workflowTools(organizationId, serverId, true)')
    expect(source).toContain('mcpPublishingKeys.builtinTools(organizationId, serverId)')
    expect(source).toContain('mcpPublishingKeys.workflowCandidates(organizationId)')
    expect(source).toContain('useReconcileMcpWorkflowToolsMutation')
    expect(source).toContain('reconcileMcpWorkflowTools')
    expect(source).toContain('expectedVersion')
    expect(source).toContain("error.code === 'VERSION_CONFLICT'")
    expect(source).toContain('refetchQueries')
    expect(source).toContain('useAttachMcpWorkflowMutation')
    expect(source).toContain('refetchAfterAttachConflict')
    expect(source).toContain("error.code === 'TOOL_CONFLICT'")
    expect(source).toContain('invalidateMcpPublishingAfterDeploymentChange')
    expect(source).toContain('removeQueries')
    expect(source).toContain('isAmbiguousMutationFailure')
    expect(source).toContain('onError: error => reconcileAmbiguousMutation')
  })
})
