import type {
  CreateMcpServerRequest,
  McpKeyListResponse,
  McpServer,
  McpServerListResponse,
} from '@/types/mcp-publishing'
import {
  MCP_BUILTIN_TOOL_NAMES,
  MCP_MAX_TOOLS_PER_SERVER,
  type CreateMcpServerDraft,
} from '@/types/mcp-publishing'
import { toOptionalExpiryIso } from '@/lib/mcp/validation'

export function createInitialMcpServerDraft(): CreateMcpServerDraft {
  return {
    name: '',
    description: '',
    mode: 'general',
    allDeployedAcknowledged: false,
    advanced: {
      workflowScope: 'all_deployed',
      workflowTools: [],
      builtinTools: [...MCP_BUILTIN_TOOL_NAMES],
      initialKeyName: 'Primary client',
      keyExpiryMode: 'default',
      keyExpiresOn: '',
      rateLimitPerMinute: 180,
    },
  }
}

export function validateMcpCreateScope(
  draft: CreateMcpServerDraft
): string | null {
  const workflowScope =
    draft.mode === 'general'
      ? 'all_deployed'
      : draft.advanced.workflowScope
  const selectedWorkflowLimit =
    MCP_MAX_TOOLS_PER_SERVER - draft.advanced.builtinTools.length
  if (workflowScope === 'all_deployed' && !draft.allDeployedAcknowledged) {
    return 'Acknowledge that existing keys will gain access to workflows deployed in the future.'
  }
  if (
    workflowScope === 'selected' &&
    draft.advanced.workflowTools.length === 0
  ) {
    return 'Select at least one eligible deployed workflow.'
  }
  if (
    workflowScope === 'selected' &&
    draft.advanced.workflowTools.length > selectedWorkflowLimit
  ) {
    return `Select no more than ${selectedWorkflowLimit} deployed workflows with the current built-in tools.`
  }
  return null
}

export function buildCreateMcpServerRequest(
  draft: CreateMcpServerDraft,
  now = new Date()
): CreateMcpServerRequest {
  const advanced = draft.advanced
  const general = draft.mode === 'general'
  const workflowScope = general ? 'all_deployed' : advanced.workflowScope
  const expiry = general || advanced.keyExpiryMode === 'default'
    ? { value: undefined }
    : advanced.keyExpiresOn
      ? toOptionalExpiryIso(advanced.keyExpiresOn, now)
      : { error: 'Choose an expiration date.' }
  if (expiry.error) throw new Error(expiry.error)

  return {
    name: draft.name,
    ...(draft.description ? { description: draft.description } : {}),
    access_mode: 'private',
    oauth_enabled: false,
    workflow_scope: workflowScope,
    workflow_tools: workflowScope === 'all_deployed' ? [] : advanced.workflowTools,
    builtin_tools: general
      ? [...MCP_BUILTIN_TOOL_NAMES]
      : advanced.builtinTools,
    initial_key_name: general
      ? 'Primary client'
      : advanced.initialKeyName.trim(),
    ...(!expiry.value ? {} : { key_expires_at: expiry.value }),
    rate_limit_per_minute: general
      ? 180
      : advanced.rateLimitPerMinute,
  }
}

interface RecoveryApi {
  listServers: (organizationId: string) => Promise<McpServerListResponse>
  listKeys: (organizationId: string, serverId: string) => Promise<McpKeyListResponse>
}

export async function recoverAmbiguousMcpServerCreation({
  organizationId,
  serverName,
  initialKeyName,
  api,
}: {
  organizationId: string
  serverName: string
  initialKeyName: string
  api: RecoveryApi
}): Promise<
  | { status: 'not-found' }
  | { status: 'recovered'; server: McpServer; unusableInitialKey: { id: string; name: string } | null }
> {
  const servers = await api.listServers(organizationId)
  const server = servers.servers.find(
    candidate => candidate.name.toLocaleLowerCase() === serverName.trim().toLocaleLowerCase()
  )
  if (!server) return { status: 'not-found' }

  const keys = await api.listKeys(organizationId, server.id)
  const unusableInitialKey = keys.keys.find(key => key.name === initialKeyName) ?? null
  return {
    status: 'recovered',
    server,
    unusableInitialKey: unusableInitialKey
      ? { id: unusableInitialKey.id, name: unusableInitialKey.name }
      : null,
  }
}
