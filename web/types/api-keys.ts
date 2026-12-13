export interface ApiKey {
  id: string
  name: string
  key_hint: string
  masked_key: string
  organization_id: string | null
  expires_at: string | null
  is_expired: boolean
  is_active: boolean
  rate_limit_per_minute: number
  last_used_at: string | null
  created_at: string
  revoked_at: string | null
}

export interface CreateApiKeyRequest {
  name: string
  organization_id?: string
  expires_at?: string
  rate_limit_per_minute?: number
}

export interface CreateApiKeyResponse extends ApiKey {
  key: string
}

export interface ApiKeysListResponse {
  keys: ApiKey[]
  total: number
  max_keys: number
}

export interface RevokeApiKeyResponse {
  success: boolean
  message: string
}
