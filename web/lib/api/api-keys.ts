// Modified for the self-hosted version of ModuleX.

import { publicApi } from '@/lib/backend'
import { createClientHeaders } from '@/lib/auth/client-utils'
import type {
  ApiKey,
  ApiKeysListResponse,
  CreateApiKeyRequest,
  CreateApiKeyResponse,
  RevokeApiKeyResponse,
} from '@/types/api-keys'

const modulexServerUrl = publicApi()

interface ApiKeyErrorResponse {
  detail: string | { message?: string }
}

async function handleResponse<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const errorData = await response.json().catch(() => ({ detail: 'Unknown error' })) as ApiKeyErrorResponse
    const message = typeof errorData.detail === 'string'
      ? errorData.detail
      : errorData.detail?.message || `HTTP ${response.status}`
    throw new Error(message)
  }
  return response.json()
}

export async function listApiKeys(): Promise<ApiKeysListResponse> {
  const headers = await createClientHeaders({ includeOrganization: false })

  const response = await fetch(`${modulexServerUrl}/api-keys`, {
    method: 'GET',
    headers,
  })

  return handleResponse<ApiKeysListResponse>(response)
}

export async function getApiKey(id: string): Promise<ApiKey> {
  const headers = await createClientHeaders({ includeOrganization: false })

  const response = await fetch(`${modulexServerUrl}/api-keys/${id}`, {
    method: 'GET',
    headers,
  })

  return handleResponse<ApiKey>(response)
}

export async function createApiKey(data: CreateApiKeyRequest): Promise<CreateApiKeyResponse> {
  const headers = await createClientHeaders({ includeOrganization: false })

  const response = await fetch(`${modulexServerUrl}/api-keys`, {
    method: 'POST',
    headers,
    body: JSON.stringify(data),
  })

  return handleResponse<CreateApiKeyResponse>(response)
}

export async function revokeApiKey(id: string): Promise<RevokeApiKeyResponse> {
  const headers = await createClientHeaders({ includeOrganization: false })

  const response = await fetch(`${modulexServerUrl}/api-keys/${id}`, {
    method: 'DELETE',
    headers,
  })

  return handleResponse<RevokeApiKeyResponse>(response)
}

export const apiKeysAPI = {
  list: listApiKeys,
  get: getApiKey,
  create: createApiKey,
  revoke: revokeApiKey,
}
