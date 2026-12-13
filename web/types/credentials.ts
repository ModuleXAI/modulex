// Modified for the self-hosted version of ModuleX.
export type AuthType = 'oauth2' | 'api_key' | 'bearer_token' | 'custom' | 'internal'
export type IntegrationType = 'tool' | 'llm_provider' | 'knowledge_provider'

// MCP Server metadata types
export interface MCPTool {
  name: string
  description: string
  input_schema: Record<string, any>
}

export interface MCPServerInfo {
  url: string
  name: string
  version: string
  transport_type: string
  protocol_version: string
}

export interface MCPServerMetadata {
  tools?: MCPTool[]
  prompts?: any[]
  resources?: any[]
  tool_count?: number
  server_info?: MCPServerInfo
  discovered_at?: string
  refresh_count?: number
  last_refreshed_at?: string
}

export interface Credential {
  credential_id: string
  integration_name: string
  integration_type: IntegrationType
  display_name: string
  auth_type: AuthType
  is_default: boolean
  created_at: string
  updated_at: string
  last_used_at: string | null
  expires_at: string | null
  credentials_metadata?: MCPServerMetadata
}

export interface CredentialDetail extends Credential {
  organization_id: string
  created_by: string | null
  created_by_email?: string | null
  auth_data_masked?: string | Record<string, string> // Can be string now
}

export interface CreateAPIKeyRequest {
  integration_name: string
  // Keyed by the integration's schema field name VERBATIM (often `api_key`, but may be
  // prefixed e.g. `ELEVENLABS_API_KEY`). The backend substitutes by exact name.
  auth_data: Record<string, string>
  display_name?: string
  make_default?: boolean
  metadata?: Record<string, any>
}

export interface CreateBearerRequest {
  integration_name: string
  // Keyed by the integration's schema field name VERBATIM (often `bearer_token`).
  auth_data: Record<string, string>
  display_name?: string
  make_default?: boolean
  expires_at?: string
  metadata?: Record<string, any>
}

export interface OAuth2InitiateComposerLinkage {
  composer_chat_id: string
  composer_request_id: string
  composer_llm_config: {
    integration_name: string
    provider_id: string
    model_id: string
    credential_id?: string
  }
}

export interface OAuth2InitiateRequest {
  integration_name: string
  use_modulex_oauth: boolean
  custom_oauth_config?: {
    client_id: string
    client_secret: string
  }
  redirect_uri: string
  display_name?: string
  make_default?: boolean
  scope?: string
  // Per-user OAuth2 setup EnvVars (e.g. merchant_id), keyed by the raw EnvVar.name.
  // The backend filters to its inject-flagged keys and folds them into auth_data at callback.
  env_var_values?: Record<string, string>
  // Phase 1b composer linkage — all three fields must be set together, or all
  // three omitted. Partial sets return HTTP 400 on the backend.
  composer_chat_id?: string
  composer_request_id?: string
  composer_llm_config?: OAuth2InitiateComposerLinkage['composer_llm_config']
}

export interface OAuth2InitiateResponse {
  authorization_url: string
  state: string
}

export type OAuthCallbackResultMessage =
  | {
      type: 'oauth_callback_success'
      integrationName: string | null
      credentialId: string | null
    }
  | {
      type: 'oauth_callback_error'
      integrationName: string | null
      errorCode: string | null
      message: string
    }

export function isOAuthCallbackResultMessage(
  data: unknown,
): data is OAuthCallbackResultMessage {
  if (!data || typeof data !== 'object') return false
  const type = (data as { type?: unknown }).type
  return type === 'oauth_callback_success' || type === 'oauth_callback_error'
}

export interface CreateCustomAuthRequest {
  integration_name: string
  auth_type: string
  auth_data: Record<string, string>
  display_name?: string
  make_default?: boolean
  metadata?: Record<string, any>
}

// Field definition from setup_environment_variables or fields array
export interface AuthFieldDefinition {
  name: string
  display_name?: string
  label?: string
  description?: string
  type?: 'text' | 'password' | 'url' | 'number' | 'string'
  required?: boolean
  placeholder?: string
  default?: string
  // New fields for custom auth schemas
  sensitive?: boolean  // If true, render as password input
  sample_format?: string  // Example format to show as placeholder
  validation_regex?: string  // Client-side validation pattern for the field value
  only_for_custom?: boolean  // true = custom-OAuth-app cred (client_id/secret); false = per-user input (rendered in OAuth2 dialog)
}

export interface UsageStats {
  credential_id: string
  total_calls: number
  successful_calls: number
  failed_calls: number
  success_rate: number
  action_breakdown: Record<string, number>
  start_date: string | null
  end_date: string | null
}

export interface AuditLog {
  id: string
  credential_id: string
  event_type: 'created' | 'updated' | 'deleted' | 'rotated' | 'revoked'
  user_id: string | null
  changes: Record<string, any>
  ip_address: string | null
  user_agent: string | null
  timestamp: string
}

export interface TestCredentialResponse {
  credential_id: string
  is_valid: boolean
  message: string
  tested_at: string
}

export interface TestTemporaryCredentialRequest {
  integration_name: string
  auth_type: string
  auth_data: Record<string, string>
}

export interface TestTemporaryCredentialResponse {
  is_valid: boolean
  message: string
  tested_at: string
  test_method: string
  integration_name: string
  auth_type: string
  test_endpoint?: string
  status_code?: number
  cost_level?: string
}

export interface UpdateCredentialRequest {
  display_name?: string
  metadata?: Record<string, any>
}

export interface ListCredentialsParams {
  integration_name?: string
  auth_type?: string
  limit?: number
  offset?: number
}

// Grouped Response Types
export interface IntegrationGroup {
  integration_name: string
  display_name: string
  integration_type: IntegrationType
  total_count: number
  auth_types: AuthType[]
  credentials: Credential[]
  /** Iconify icon name for the integration (e.g. 'logos:slack-icon'). */
  logo?: string | null
}

export interface GroupedResponse {
  integrations: Record<string, IntegrationGroup>
  total_credentials: number
  total_integrations: number
  filters: {
    auth_type: string | null
  }
}

export interface FlatResponse {
  credentials: Credential[]
  total_count: number
  integration_name: string
  filters: {
    auth_type: string | null
  }
}

export type CredentialsResponse = GroupedResponse | FlatResponse

// Type Guards
export function isGroupedResponse(response: CredentialsResponse): response is GroupedResponse {
  return 'integrations' in response
}
