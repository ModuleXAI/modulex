import { describe, expect, test } from 'bun:test'

import { McpApiError } from '@/types/mcp-publishing'
import { mcpPublishingErrorMessage } from './error-messages'

describe('MCP publishing error messages', () => {
  test.each([
    [
      'ALL_DEPLOYED_SCOPE_UNAVAILABLE',
      'All deployed workflow publishing is not enabled in this environment. Choose Selected workflows or try again later.',
    ],
    [
      'SCOPE_MANAGED_TOOL',
      'Workflow membership is managed automatically for this server.',
    ],
    [
      'PUBLICATION_BUSY',
      'Another publication update is in progress. Try again in a moment.',
    ],
    [
      'INVALID_WORKFLOW_SCOPE',
      'The workflow scope is invalid. Review the selection and try again.',
    ],
    [
      'INVALID_CURSOR',
      'The workflow list changed while it was loading. Reload the list and try again.',
    ],
    [
      'VERSION_CONFLICT',
      'The MCP server configuration changed. Review the latest data and try again.',
    ],
  ])('maps %s to intentional UI copy', (code, expected) => {
    expect(
      mcpPublishingErrorMessage(
        new McpApiError(409, code, 'Backend detail')
      )
    ).toBe(expected)
  })

  test('preserves an actionable backend message for other errors', () => {
    expect(
      mcpPublishingErrorMessage(
        new McpApiError(422, 'INVALID_TOOL_INTERFACE', 'Fix the workflow schema')
      )
    ).toBe('Fix the workflow schema')
  })
})
