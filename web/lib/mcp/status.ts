import type {
  McpBuiltinTool,
  McpKey,
  McpKeyStatus,
  McpServer,
  McpServerStatus,
  McpViewStatus,
  McpWorkflowTool,
  McpWorkflowToolViewStatus,
} from '@/types/mcp-publishing'
import { MCP_BUILTIN_TOOL_NAMES } from '@/types/mcp-publishing'

export function getMcpKeyViewStatus(
  key: McpKey,
  now = new Date()
): McpViewStatus<McpKeyStatus> & { active: boolean } {
  const nowMs = now.getTime()
  if (key.revoked_at) return { status: 'revoked', label: 'Revoked', kind: 'error', active: false }
  if (new Date(key.expires_at).getTime() <= nowMs) {
    return { status: 'expired', label: 'Expired', kind: 'archived', active: false }
  }
  if (key.scheduled_revocation_at) {
    if (new Date(key.scheduled_revocation_at).getTime() <= nowMs) {
      return { status: 'inactive', label: 'Inactive', kind: 'archived', active: false }
    }
    return { status: 'rotating', label: 'Rotating', kind: 'warning', active: true }
  }
  if (new Date(key.not_before).getTime() > nowMs) {
    return { status: 'not-active-yet', label: 'Not active yet', kind: 'pending', active: false }
  }
  return { status: 'active', label: 'Active', kind: 'success', active: true }
}

export function getMcpWorkflowToolViewStatus(
  tool: McpWorkflowTool,
  transientDeleted = false
): McpViewStatus<McpWorkflowToolViewStatus> {
  if (transientDeleted) return { status: 'deleted', label: 'Deleted', kind: 'archived' }
  if (tool.archived_at) return { status: 'archived', label: 'Archived', kind: 'archived' }
  if (tool.sync_status === 'invalid') return { status: 'invalid', label: 'Invalid', kind: 'error' }
  if (tool.sync_status === 'stale') return { status: 'stale', label: 'Stale', kind: 'warning' }
  return { status: 'active', label: 'Active', kind: 'success' }
}

export function getMcpServerViewStatus(
  server: McpServer
): McpViewStatus<McpServerStatus> {
  if (server.status === 'active') {
    return { status: 'active', label: 'Active', kind: 'success' }
  }
  if (server.status === 'revoked') {
    return { status: 'revoked', label: 'Revoked', kind: 'warning' }
  }
  return { status: 'deleted', label: 'Deleted', kind: 'archived' }
}

export function coalesceBuiltinTools(tools: McpBuiltinTool[]): McpBuiltinTool[] {
  const latest = new Map<McpBuiltinTool['tool_name'], McpBuiltinTool>()
  for (const tool of tools) {
    const existing = latest.get(tool.tool_name)
    if (!existing || new Date(tool.created_at).getTime() > new Date(existing.created_at).getTime()) {
      latest.set(tool.tool_name, tool)
    }
  }
  return MCP_BUILTIN_TOOL_NAMES.flatMap(name => {
    const tool = latest.get(name)
    return tool ? [tool] : []
  })
}
