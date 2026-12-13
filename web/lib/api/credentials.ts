// Modified for the self-hosted version of ModuleX.
import type {
  Credential,
  CredentialDetail,
  CreateAPIKeyRequest,
  CreateBearerRequest,
  CreateCustomAuthRequest,
  OAuth2InitiateRequest,
  OAuth2InitiateResponse,
  UsageStats,
  AuditLog,
  TestCredentialResponse,
  TestTemporaryCredentialRequest,
  TestTemporaryCredentialResponse,
  UpdateCredentialRequest,
  ListCredentialsParams,
  CredentialsResponse,
  GroupedResponse,
  FlatResponse,
} from '@/types/credentials'
import { getSelectedOrganizationId } from '@/lib/utils/organization'

async function handleResponse<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const errorData = await response.json().catch(() => ({ message: 'Unknown error' }))
    throw new Error(errorData.message || `HTTP ${response.status}: ${response.statusText}`)
  }

  if (response.status === 204) {
    return null as T
  }

  return response.json()
}

export const credentialsAPI = {
  /**
   * List all credentials with optional filters
   * Returns GroupedResponse when no integration_name filter, FlatResponse otherwise
   */
  async list(params?: ListCredentialsParams): Promise<CredentialsResponse> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const searchParams = new URLSearchParams({ organization_id: organizationId })

    if (params?.integration_name) searchParams.set('integration_name', params.integration_name)
    if (params?.auth_type) searchParams.set('auth_type', params.auth_type)
    if (params?.limit) searchParams.set('limit', String(params.limit))
    if (params?.offset) searchParams.set('offset', String(params.offset))

    const response = await fetch(`/api/credentials?${searchParams}`)
    return handleResponse<CredentialsResponse>(response)
  },

  /**
   * Get detailed information about a specific credential
   */
  async get(credentialId: string, includeMasked = false): Promise<CredentialDetail> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const searchParams = new URLSearchParams({ organization_id: organizationId })
    if (includeMasked) {
      searchParams.set('include_masked', 'true')
    }

    const response = await fetch(`/api/credentials/${credentialId}?${searchParams}`)
    return handleResponse<CredentialDetail>(response)
  },

  /**
   * Create a new API Key credential
   */
  async createAPIKey(data: CreateAPIKeyRequest): Promise<Credential> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const response = await fetch('/api/credentials', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Organization-ID': organizationId,
      },
      body: JSON.stringify(data),
    })
    return handleResponse<Credential>(response)
  },

  /**
   * Create a new Bearer token credential
   */
  async createBearer(data: CreateBearerRequest): Promise<Credential> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const response = await fetch('/api/credentials', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Organization-ID': organizationId,
      },
      body: JSON.stringify(data),
    })
    return handleResponse<Credential>(response)
  },


  /**
   * Create a credential with custom auth type
   * Used for integrations with dynamic field definitions
   */
  async createCustom(data: CreateCustomAuthRequest): Promise<Credential> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const response = await fetch('/api/credentials', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Organization-ID': organizationId,
      },
      body: JSON.stringify(data),
    })
    return handleResponse<Credential>(response)
  },

  /**
   * Initiate OAuth2 flow
   */
  async initiateOAuth2(data: OAuth2InitiateRequest): Promise<OAuth2InitiateResponse> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const response = await fetch('/api/credentials/oauth2/initiate', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Organization-ID': organizationId,
      },
      body: JSON.stringify(data),
    })
    return handleResponse<OAuth2InitiateResponse>(response)
  },

  /**
   * Update a credential's metadata
   */
  async update(credentialId: string, data: UpdateCredentialRequest): Promise<Credential> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const response = await fetch(`/api/credentials/${credentialId}?organization_id=${organizationId}`, {
      method: 'PUT',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(data),
    })
    return handleResponse<Credential>(response)
  },

  /**
   * Delete a credential (soft delete by default)
   */
  async delete(credentialId: string, hardDelete = false): Promise<void> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const searchParams = new URLSearchParams({ organization_id: organizationId })
    if (hardDelete) {
      searchParams.set('hard_delete', 'true')
    }

    const response = await fetch(`/api/credentials/${credentialId}?${searchParams}`, {
      method: 'DELETE',
    })
    return handleResponse<void>(response)
  },

  /**
   * Test if a credential is valid
   */
  async test(credentialId: string): Promise<TestCredentialResponse> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const response = await fetch(`/api/credentials/${credentialId}/test?organization_id=${organizationId}`, {
      method: 'POST',
    })
    return handleResponse<TestCredentialResponse>(response)
  },

  /**
   * Test a temporary credential before creating it
   */
  async testTemporary(data: TestTemporaryCredentialRequest): Promise<TestTemporaryCredentialResponse> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const response = await fetch('/api/credentials/test-temporary', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Organization-ID': organizationId,
      },
      body: JSON.stringify(data),
    })
    return handleResponse<TestTemporaryCredentialResponse>(response)
  },

  /**
   * Get usage statistics for a credential
   */
  async getUsage(credentialId: string, startDate?: string, endDate?: string): Promise<UsageStats> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const searchParams = new URLSearchParams({ organization_id: organizationId })
    if (startDate) searchParams.set('start_date', startDate)
    if (endDate) searchParams.set('end_date', endDate)

    const response = await fetch(`/api/credentials/${credentialId}/usage?${searchParams}`)
    return handleResponse<UsageStats>(response)
  },

  /**
   * Get audit logs for a credential
   */
  async getAuditLogs(credentialId: string, limit = 50, offset = 0): Promise<AuditLog[]> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const searchParams = new URLSearchParams({
      organization_id: organizationId,
      limit: String(limit),
      offset: String(offset),
    })

    const response = await fetch(`/api/credentials/${credentialId}/audit?${searchParams}`)
    return handleResponse<AuditLog[]>(response)
  },

  /**
   * Manually refresh an OAuth2 token
   */
  async refreshOAuth2(credentialId: string): Promise<Credential> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const response = await fetch(`/api/credentials/${credentialId}/oauth2/refresh?organization_id=${organizationId}`, {
      method: 'POST',
    })
    return handleResponse<Credential>(response)
  },

  /**
   * Set a credential as default for its tool
   */
  async setDefault(credentialId: string): Promise<Credential> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const response = await fetch(`/api/credentials/${credentialId}/set-default?organization_id=${organizationId}`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
    })
    return handleResponse<Credential>(response)
  },

  /**
   * Refresh discovery for MCP server credentials (refresh tools/prompts/resources)
   */
  async refreshDiscovery(credentialId: string): Promise<Credential> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const response = await fetch(`/api/credentials/${credentialId}/refresh-discovery?organization_id=${organizationId}`, {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
    })
    return handleResponse<Credential>(response)
  },
}
