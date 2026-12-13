import type { StatusKind } from '@/lib/status-styles'

export type McpServerStatus = 'active' | 'revoked' | 'deleted'
export type McpAccessMode = 'private' | 'public'
export type McpWorkflowScope = 'selected' | 'all_deployed'
export type McpPublicationStatus = 'healthy' | 'degraded'
export const MCP_MAX_TOOLS_PER_SERVER = 100

export interface McpWorkflowToolCounts {
  current: number
  invalid: number
  archived: number
  unmaterialized: number
}

export interface McpWorkflowScopeIssue {
  code: string
  workflow_id: string
  workflow_name: string
}

export interface McpServer {
  id: string
  organization_id: string
  name: string
  description: string | null
  status: McpServerStatus
  access_mode: McpAccessMode
  oauth_enabled: boolean
  version: number
  serve_url: string
  workflow_scope: McpWorkflowScope
  publication_status: McpPublicationStatus
  workflow_tool_counts: McpWorkflowToolCounts
  workflow_scope_issues: McpWorkflowScopeIssue[]
  created_at: string
  updated_at: string
}

export interface McpServerListResponse {
  servers: McpServer[]
}

export interface CreateMcpWorkflowToolInput {
  workflow_id: string
  external_name: string | null
  description_override: string | null
  timeout_seconds: number
}

export interface CreateMcpServerRequest {
  name: string
  description?: string
  access_mode: 'private'
  oauth_enabled: false
  initial_key_name: string
  key_expires_at?: string
  rate_limit_per_minute: number
  builtin_tools: McpBuiltinToolName[]
  workflow_scope: McpWorkflowScope
  workflow_tools: CreateMcpWorkflowToolInput[]
}

export interface CreateMcpServerResponse {
  server: McpServer
  initial_key: OneTimeMcpKey
  publication_summary: McpPublicationSummary
}

export interface McpPublicationSummary extends McpWorkflowToolCounts {
  publication_status: McpPublicationStatus
}

export interface UpdateMcpServerRequest {
  expected_version: number
  name?: string
  description?: string | null
  access_mode?: 'private'
  oauth_enabled?: false
}

export interface McpKey {
  id: string
  name: string
  key_hint: string
  rate_limit_per_minute: number
  not_before: string
  expires_at: string
  created_at: string
  revoked_at: string | null
  scheduled_revocation_at: string | null
}

export interface OneTimeMcpKey extends McpKey {
  key: string
}

export interface McpKeyListResponse {
  keys: McpKey[]
}

export interface CreateMcpKeyRequest {
  name: string
  expires_at?: string
  rate_limit_per_minute: number
}

export interface RotateMcpKeyRequest {
  name?: string
  expires_at?: string
  rate_limit_per_minute?: number
  grace_hours: number
}

export type McpKeyStatus =
  | 'active'
  | 'rotating'
  | 'not-active-yet'
  | 'inactive'
  | 'expired'
  | 'revoked'

export interface McpWorkflowTool {
  id: string
  workflow_id: string
  source_deployment_id: string
  external_name: string
  description: string | null
  input_schema: Record<string, unknown> | null
  sync_status: string
  sync_error_code: string | null
  workflow_name: string | null
  source_deployment_version: string | null
  managed_by_scope: boolean
  timeout_seconds: number
  archived_at: string | null
  created_at: string
  updated_at: string
}

export interface McpWorkflowToolListResponse {
  tools: McpWorkflowTool[]
  scope_issues: McpWorkflowScopeIssue[]
}

export interface AttachMcpWorkflowRequest {
  workflow_id: string
  external_name?: string | null
  description_override?: string | null
  timeout_seconds: number
}

export interface ReconcileMcpWorkflowScopeRequest {
  expected_version: number
}

export interface McpWorkflowCandidate {
  workflow_id: string
  name: string
  description: string | null
  live_deployment_id: string
  live_deployment_version: string
  default_tool_name: string
  eligible: boolean
  ineligible_reason: string | null
  updated_at: string
}

export interface McpWorkflowCandidateListResponse {
  items: McpWorkflowCandidate[]
  next_cursor: string | null
}

export type McpWorkflowToolViewStatus =
  | 'active'
  | 'stale'
  | 'invalid'
  | 'archived'
  | 'deleted'

export const MCP_BUILTIN_TOOL_NAMES = [
  'workflows_list_available',
  'files_list',
  'files_get_content',
  'files_write_text',
  'files_append_text',
  'knowledge_list',
  'knowledge_search',
] as const

export type McpBuiltinToolName = (typeof MCP_BUILTIN_TOOL_NAMES)[number]

export interface McpBuiltinTool {
  id: string
  tool_name: McpBuiltinToolName
  enabled: boolean
  created_at: string
  updated_at: string
}

export interface McpBuiltinToolListResponse {
  tools: McpBuiltinTool[]
}

export class McpApiError extends Error {
  readonly name = 'McpApiError'

  constructor(
    readonly status: number,
    readonly code: string | undefined,
    message: string,
    readonly retryAfterSeconds?: number,
    readonly correlationId?: string
  ) {
    super(message)
    Object.setPrototypeOf(this, McpApiError.prototype)
  }
}

export type McpCreateMode = 'general' | 'advanced'

export interface McpCreateAdvancedDraft {
  workflowScope: McpWorkflowScope
  workflowTools: CreateMcpWorkflowToolInput[]
  builtinTools: McpBuiltinToolName[]
  initialKeyName: string
  keyExpiryMode: 'default' | 'custom'
  keyExpiresOn: string
  rateLimitPerMinute: number
}

export interface CreateMcpServerDraft {
  name: string
  description: string
  mode: McpCreateMode
  allDeployedAcknowledged: boolean
  advanced: McpCreateAdvancedDraft
}

export type McpDetailSection = 'overview' | 'tools' | 'keys' | 'connect'

export type McpSettingsView =
  | { type: 'list' }
  | { type: 'create'; step: 1 | 2 }
  | { type: 'secret'; server: McpServer; key: OneTimeMcpKey }
  | { type: 'detail'; serverId: string; section: McpDetailSection }
  | { type: 'rotation-secret'; server: McpServer; key: OneTimeMcpKey }

export interface McpViewStatus<T extends string> {
  status: T
  label: string
  kind: StatusKind
}
