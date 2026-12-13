import { McpApiError } from '@/types/mcp-publishing'

const MCP_ERROR_MESSAGES: Record<string, string> = {
  ALL_DEPLOYED_SCOPE_UNAVAILABLE:
    'All deployed workflow publishing is not enabled in this environment. Choose Selected workflows or try again later.',
  SCOPE_MANAGED_TOOL:
    'Workflow membership is managed automatically for this server.',
  PUBLICATION_BUSY:
    'Another publication update is in progress. Try again in a moment.',
  INVALID_WORKFLOW_SCOPE:
    'The workflow scope is invalid. Review the selection and try again.',
  INVALID_CURSOR:
    'The workflow list changed while it was loading. Reload the list and try again.',
  VERSION_CONFLICT:
    'The MCP server configuration changed. Review the latest data and try again.',
}

export function mcpPublishingErrorMessage(error: unknown): string {
  if (!(error instanceof McpApiError)) {
    return 'The MCP publishing request failed. Try again.'
  }
  return (error.code && MCP_ERROR_MESSAGES[error.code]) || error.message
}
