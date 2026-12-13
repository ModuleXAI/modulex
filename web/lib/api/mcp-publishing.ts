// Modified for the self-hosted version of ModuleX.

import { publicApi } from '@/lib/backend'
import { createClientHeaders } from '@/lib/auth/client-utils'
import type {
  AttachMcpWorkflowRequest,
  CreateMcpKeyRequest,
  CreateMcpServerRequest,
  CreateMcpServerResponse,
  McpBuiltinTool,
  McpBuiltinToolListResponse,
  McpBuiltinToolName,
  McpKey,
  McpKeyListResponse,
  McpServer,
  McpServerListResponse,
  McpPublicationSummary,
  McpWorkflowCandidateListResponse,
  McpWorkflowTool,
  McpWorkflowToolListResponse,
  OneTimeMcpKey,
  ReconcileMcpWorkflowScopeRequest,
  RotateMcpKeyRequest,
  UpdateMcpServerRequest,
} from '@/types/mcp-publishing'
import { McpApiError } from '@/types/mcp-publishing'

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function nonEmptyString(value: unknown): string | undefined {
  return typeof value === 'string' && value.trim() ? value : undefined
}

function finiteNumber(value: unknown): number | undefined {
  if (typeof value === 'number' && Number.isFinite(value)) return value
  if (typeof value === 'string' && value.trim()) {
    const parsed = Number(value)
    if (Number.isFinite(parsed)) return parsed
  }
  return undefined
}

function validationMessage(detail: unknown[]): string | undefined {
  const first = detail.find(isRecord)
  if (!first) return undefined
  const message = nonEmptyString(first.msg)
  const location = Array.isArray(first.loc)
    ? first.loc.filter(value => typeof value === 'string' || typeof value === 'number')
    : []
  const field = location.at(-1)
  return message ? (field ? `${String(field)}: ${message}` : message) : undefined
}

export async function parseMcpApiError(response: Response): Promise<McpApiError> {
  const raw = await response.text().catch(() => '')
  let body: unknown = null
  if (raw) {
    try {
      body = JSON.parse(raw)
    } catch {
      body = raw
    }
  }

  const record = isRecord(body) ? body : undefined
  const detail = record?.detail
  const candidate = isRecord(detail) ? detail : record
  const code = nonEmptyString(candidate?.code)
  const retryAfterSeconds =
    finiteNumber(response.headers.get('Retry-After')) ??
    finiteNumber(candidate?.retry_after) ??
    finiteNumber(candidate?.retry_after_seconds)
  const correlationId =
    nonEmptyString(response.headers.get('X-Correlation-ID')) ??
    nonEmptyString(candidate?.correlation_id)

  let message =
    nonEmptyString(candidate?.message) ??
    nonEmptyString(candidate?.reason) ??
    (typeof detail === 'string' ? nonEmptyString(detail) : undefined) ??
    (Array.isArray(detail) ? validationMessage(detail) : undefined) ??
    (typeof body === 'string' ? nonEmptyString(body) : undefined)

  if (response.status === 401) {
    message = 'Your session expired. Sign in again to continue.'
  } else if (response.status === 503) {
    message = 'ModuleX MCP is temporarily unavailable. Try again in a moment.'
  }

  return new McpApiError(
    response.status,
    code,
    message ?? `MCP request failed (${response.status}).`,
    retryAfterSeconds,
    correlationId
  )
}

function modulexHost(): string {
  const host = publicApi()?.replace(/\/$/, '')
  if (!host) throw new McpApiError(0, 'BACKEND_NOT_CONFIGURED', 'Backend URL is not configured.')
  return host
}

async function request<T>(
  organizationId: string,
  path: string,
  init: RequestInit
): Promise<T> {
  try {
    const response = await fetch(`${modulexHost()}${path}`, {
      ...init,
      headers: await createClientHeaders({ organizationId }),
    })
    if (!response.ok) throw await parseMcpApiError(response)
    return response.json() as Promise<T>
  } catch (error) {
    if (error instanceof McpApiError) throw error
    throw new McpApiError(
      0,
      'NETWORK_ERROR',
      error instanceof Error ? error.message : 'Network request failed.'
    )
  }
}

function body(value: unknown): string {
  return JSON.stringify(value)
}

export function listMcpServers(organizationId: string): Promise<McpServerListResponse> {
  return request(organizationId, '/mcp/servers?limit=50', { method: 'GET' })
}

export function getMcpServer(organizationId: string, serverId: string): Promise<McpServer> {
  return request(organizationId, `/mcp/servers/${encodeURIComponent(serverId)}`, { method: 'GET' })
}

export function createMcpServer(
  organizationId: string,
  payload: CreateMcpServerRequest
): Promise<CreateMcpServerResponse> {
  return request(organizationId, '/mcp/servers', { method: 'POST', body: body(payload) })
}

export function updateMcpServer(
  organizationId: string,
  serverId: string,
  payload: UpdateMcpServerRequest
): Promise<McpServer> {
  return request(organizationId, `/mcp/servers/${encodeURIComponent(serverId)}`, {
    method: 'PATCH',
    body: body(payload),
  })
}

function serverLifecycle(organizationId: string, serverId: string, action: 'revoke' | 'reactivate') {
  return request<McpServer>(
    organizationId,
    `/mcp/servers/${encodeURIComponent(serverId)}/${action}`,
    { method: 'POST' }
  )
}

export function revokeMcpServer(organizationId: string, serverId: string): Promise<McpServer> {
  return serverLifecycle(organizationId, serverId, 'revoke')
}

export function reactivateMcpServer(organizationId: string, serverId: string): Promise<McpServer> {
  return serverLifecycle(organizationId, serverId, 'reactivate')
}

export function deleteMcpServer(organizationId: string, serverId: string): Promise<McpServer> {
  return request(organizationId, `/mcp/servers/${encodeURIComponent(serverId)}`, { method: 'DELETE' })
}

export function listMcpKeys(organizationId: string, serverId: string): Promise<McpKeyListResponse> {
  return request(organizationId, `/mcp/servers/${encodeURIComponent(serverId)}/keys`, { method: 'GET' })
}

export function createMcpKey(
  organizationId: string,
  serverId: string,
  payload: CreateMcpKeyRequest
): Promise<OneTimeMcpKey> {
  return request(organizationId, `/mcp/servers/${encodeURIComponent(serverId)}/keys`, {
    method: 'POST',
    body: body(payload),
  })
}

export function rotateMcpKey(
  organizationId: string,
  serverId: string,
  keyId: string,
  payload: RotateMcpKeyRequest
): Promise<OneTimeMcpKey> {
  return request(
    organizationId,
    `/mcp/servers/${encodeURIComponent(serverId)}/keys/${encodeURIComponent(keyId)}/rotate`,
    { method: 'POST', body: body(payload) }
  )
}

export function revokeMcpKey(
  organizationId: string,
  serverId: string,
  keyId: string
): Promise<McpKey> {
  return request(
    organizationId,
    `/mcp/servers/${encodeURIComponent(serverId)}/keys/${encodeURIComponent(keyId)}`,
    { method: 'DELETE' }
  )
}

export function listMcpWorkflowTools(
  organizationId: string,
  serverId: string,
  includeArchived = true
): Promise<McpWorkflowToolListResponse> {
  return request(
    organizationId,
    `/mcp/servers/${encodeURIComponent(serverId)}/workflow-tools?include_archived=${includeArchived}`,
    { method: 'GET' }
  )
}

export function listMcpWorkflowCandidates(
  organizationId: string,
  options: { cursor?: string | null; limit?: number } = {}
): Promise<McpWorkflowCandidateListResponse> {
  const params = new URLSearchParams()
  params.set('limit', String(options.limit ?? 50))
  if (options.cursor) params.set('cursor', options.cursor)
  return request(
    organizationId,
    `/mcp/workflow-candidates?${params.toString()}`,
    { method: 'GET' }
  )
}

export function reconcileMcpWorkflowTools(
  organizationId: string,
  serverId: string,
  payload: ReconcileMcpWorkflowScopeRequest
): Promise<McpPublicationSummary> {
  return request(
    organizationId,
    `/mcp/servers/${encodeURIComponent(serverId)}/workflow-tools/reconcile`,
    { method: 'POST', body: body(payload) }
  )
}

export function attachMcpWorkflow(
  organizationId: string,
  serverId: string,
  payload: AttachMcpWorkflowRequest
): Promise<McpWorkflowTool> {
  return request(organizationId, `/mcp/servers/${encodeURIComponent(serverId)}/workflow-tools`, {
    method: 'POST',
    body: body(payload),
  })
}

function workflowToolAction(
  organizationId: string,
  serverId: string,
  toolId: string,
  action: 'synchronize' | 'archive' | 'restore'
): Promise<McpWorkflowTool> {
  return request(
    organizationId,
    `/mcp/servers/${encodeURIComponent(serverId)}/workflow-tools/${encodeURIComponent(toolId)}/${action}`,
    { method: 'POST' }
  )
}

export function synchronizeMcpWorkflowTool(organizationId: string, serverId: string, toolId: string) {
  return workflowToolAction(organizationId, serverId, toolId, 'synchronize')
}

export function archiveMcpWorkflowTool(organizationId: string, serverId: string, toolId: string) {
  return workflowToolAction(organizationId, serverId, toolId, 'archive')
}

export function restoreMcpWorkflowTool(organizationId: string, serverId: string, toolId: string) {
  return workflowToolAction(organizationId, serverId, toolId, 'restore')
}

export function deleteMcpWorkflowTool(
  organizationId: string,
  serverId: string,
  toolId: string
): Promise<McpWorkflowTool> {
  return request(
    organizationId,
    `/mcp/servers/${encodeURIComponent(serverId)}/workflow-tools/${encodeURIComponent(toolId)}`,
    { method: 'DELETE' }
  )
}

export function listMcpBuiltinTools(
  organizationId: string,
  serverId: string
): Promise<McpBuiltinToolListResponse> {
  return request(organizationId, `/mcp/servers/${encodeURIComponent(serverId)}/builtin-tools`, {
    method: 'GET',
  })
}

export function enableMcpBuiltinTool(
  organizationId: string,
  serverId: string,
  toolName: McpBuiltinToolName
): Promise<McpBuiltinTool> {
  return request(
    organizationId,
    `/mcp/servers/${encodeURIComponent(serverId)}/builtin-tools/${encodeURIComponent(toolName)}`,
    { method: 'PUT' }
  )
}

export function disableMcpBuiltinTool(
  organizationId: string,
  serverId: string,
  toolName: McpBuiltinToolName
): Promise<McpBuiltinTool> {
  return request(
    organizationId,
    `/mcp/servers/${encodeURIComponent(serverId)}/builtin-tools/${encodeURIComponent(toolName)}`,
    { method: 'DELETE' }
  )
}

export const mcpPublishingAPI = {
  listServers: listMcpServers,
  getServer: getMcpServer,
  createServer: createMcpServer,
  updateServer: updateMcpServer,
  revokeServer: revokeMcpServer,
  reactivateServer: reactivateMcpServer,
  deleteServer: deleteMcpServer,
  listKeys: listMcpKeys,
  createKey: createMcpKey,
  rotateKey: rotateMcpKey,
  revokeKey: revokeMcpKey,
  listWorkflowTools: listMcpWorkflowTools,
  listWorkflowCandidates: listMcpWorkflowCandidates,
  reconcileWorkflowTools: reconcileMcpWorkflowTools,
  attachWorkflow: attachMcpWorkflow,
  synchronizeWorkflowTool: synchronizeMcpWorkflowTool,
  archiveWorkflowTool: archiveMcpWorkflowTool,
  restoreWorkflowTool: restoreMcpWorkflowTool,
  deleteWorkflowTool: deleteMcpWorkflowTool,
  listBuiltinTools: listMcpBuiltinTools,
  enableBuiltinTool: enableMcpBuiltinTool,
  disableBuiltinTool: disableMcpBuiltinTool,
}
