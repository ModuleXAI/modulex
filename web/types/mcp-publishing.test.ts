import { describe, expect, test } from 'bun:test'
import { readFileSync } from 'node:fs'

const source = readFileSync(
  new URL('./mcp-publishing.ts', import.meta.url),
  'utf8'
)

describe('MCP workflow-scope frontend contracts', () => {
  test('matches the server publication model exposed by OpenAPI', () => {
    expect(source).toContain('workflow_scope: McpWorkflowScope')
    expect(source).toContain("publication_status: McpPublicationStatus")
    expect(source).toContain('workflow_tool_counts: McpWorkflowToolCounts')
    expect(source).toContain('workflow_scope_issues: McpWorkflowScopeIssue[]')
    expect(source).toContain('unmaterialized: number')
  })

  test('matches the workflow candidate and workflow-tool OpenAPI models', () => {
    expect(source).toContain('export interface McpWorkflowCandidate')
    expect(source).toContain('live_deployment_version: string')
    expect(source).toContain('eligible: boolean')
    expect(source).toContain('ineligible_reason: string | null')
    expect(source).toContain('input_schema: Record<string, unknown> | null')
    expect(source).toContain('sync_error_code: string | null')
    expect(source).toContain('workflow_name: string | null')
    expect(source).toContain('source_deployment_version: string | null')
    expect(source).toContain('managed_by_scope: boolean')
    expect(source).toContain('scope_issues: McpWorkflowScopeIssue[]')
  })
})
