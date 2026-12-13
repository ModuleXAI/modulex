// Modified for the self-hosted version of ModuleX.

import { publicApi } from '@/lib/backend'
import { createClientHeaders } from '@/lib/auth/client-utils'
import { getCachedAuthToken } from '@/lib/auth/token-cache'

export interface Organization {
  id: string
  name: string
  slug: string
  domain: string
  is_active: boolean
  created_at: string
}

export interface Invitation {
  id: string
  organization_id: string
  organization_name: string
  role: 'admin' | 'owner'
  invited_by: string
  created_at: string
  expires_at: string
}

export interface InvitationsResponse {
  invitations: Invitation[]
}

export interface AcceptInvitationResponse {
  message: string
  organization_id: string
}

export interface CreateOrganizationRequest {
  name: string
}

export interface CreateOrganizationResponse {
  success: boolean
  message: string
  organization: Organization
}

export interface CreateOrganizationError {
  detail: {
    message: string
    code: string
    current_owned?: number
    max_allowed?: number
  }
}

import { getSelectedOrganizationId } from '@/lib/utils/organization'
import type {
  OrgSettings,
  PutLlmModelVisibilityRequest,
  PutLlmModelVisibilityResponse,
  PutComposerLlmRequest,
  PutComposerLlmResponse,
} from '@/types/organization-settings'

async function handleSettingsResponse<T>(response: Response, fallback: string): Promise<T> {
  if (!response.ok) {
    const data = await response.json().catch(() => ({}))
    throw new Error(data.error || data.detail?.message || data.message || fallback)
  }
  return response.json() as Promise<T>
}

export const organizationsAPI = {
  /**
   * Create a new organization
   * @param data - Organization creation data
   * @returns Created organization or throws error
   */
  async create(data: CreateOrganizationRequest): Promise<CreateOrganizationResponse> {
    const token = await getCachedAuthToken()
    if (!token) {
      throw new Error('Authentication required')
    }

    const modulexServerUrl = publicApi()
    if (!modulexServerUrl) {
      throw new Error('Backend URL not configured')
    }

    const response = await fetch(`${modulexServerUrl}/organizations`, {
      method: 'POST',
      headers: {
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(data),
    })

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({ detail: { message: 'Unknown error', code: 'UNKNOWN' } }))

      throw new Error(errorData.detail?.message || errorData.message || `HTTP ${response.status}: ${response.statusText}`)
    }

    return response.json()
  },

  /**
   * Invite a member to an organization
   * @param organizationId - Organization ID
   * @param email - Email to invite
   * @param role - Role to assign (admin)
   * @param message - Optional invitation message
   */
  async inviteMember(
    organizationId: string,
    email: string,
    role: 'admin',
    message?: string
  ): Promise<{ success: boolean; message: string }> {
    const response = await fetch('/api/invitations/invite', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Organization-ID': organizationId,
      },
      body: JSON.stringify({
        invited_email: email,
        role,
        invitation_message: message,
      }),
    })

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({ error: 'Unknown error' }))
      throw new Error(errorData.error || errorData.message || 'Failed to send invitation')
    }

    return response.json()
  },

  /**
   * Fetch current user's pending invitations
   */
  async fetchMyInvitations(): Promise<InvitationsResponse> {
    const response = await fetch('/api/invitations/my', {
      method: 'GET',
      headers: await createClientHeaders(),
    })

    if (!response.ok) {
      throw new Error('Failed to fetch invitations')
    }

    return response.json()
  },

  /**
   * Accept an invitation to join an organization
   * @param invitationId - Invitation ID
   */
  async acceptInvitation(invitationId: string): Promise<AcceptInvitationResponse> {
    const response = await fetch(`/api/invitations/${invitationId}/accept`, {
      method: 'POST',
      headers: await createClientHeaders(),
    })

    if (!response.ok) {
      const errorData = await response.json().catch(() => ({ error: 'Unknown error' }))
      throw new Error(errorData.error || errorData.message || 'Failed to accept invitation')
    }

    return response.json()
  },

  /**
   * Fetch user's organizations
   */
  async fetchMyOrganizations(): Promise<{ organizations: Organization[]; total: number }> {
    const token = await getCachedAuthToken()
    if (!token) {
      throw new Error('Authentication required')
    }

    const modulexServerUrl = publicApi()
    if (!modulexServerUrl) {
      throw new Error('Backend URL not configured')
    }

    const response = await fetch(`${modulexServerUrl}/auth/me/organizations`, {
      method: 'GET',
      headers: await createClientHeaders({ includeOrganization: false }),
    })

    if (!response.ok) {
      throw new Error('Failed to fetch organizations')
    }

    const data = await response.json()
    return {
      organizations: data.organizations || [],
      total: data.total || 0,
    }
  },

  /**
   * Per-org LLM settings (model visibility + composer default). The selected org is
   * carried by the X-Organization-ID header (createClientHeaders). Any member may read.
   */
  async getSettings(): Promise<OrgSettings> {
    const response = await fetch('/api/organizations/settings', {
      method: 'GET',
      headers: await createClientHeaders(),
    })
    const data = await handleSettingsResponse<Partial<OrgSettings>>(
      response,
      'Failed to fetch organization settings'
    )
    return {
      llm_model_visibility: data.llm_model_visibility ?? {},
      composer_llm: data.composer_llm ?? null,
    }
  },

  /** Persist the full visible-model list for an integration. Empty `models` resets to default. Admin/owner only. */
  async putLlmModelVisibility(
    body: PutLlmModelVisibilityRequest
  ): Promise<PutLlmModelVisibilityResponse> {
    const response = await fetch('/api/organizations/settings/llm-model-visibility', {
      method: 'PUT',
      headers: await createClientHeaders(),
      body: JSON.stringify(body),
    })
    return handleSettingsResponse<PutLlmModelVisibilityResponse>(
      response,
      'Failed to update model visibility'
    )
  },

  /** Set the org's default composer model. Admin/owner only. */
  async putComposerLlm(body: PutComposerLlmRequest): Promise<PutComposerLlmResponse> {
    const response = await fetch('/api/organizations/settings/composer-llm', {
      method: 'PUT',
      headers: await createClientHeaders(),
      body: JSON.stringify(body),
    })
    return handleSettingsResponse<PutComposerLlmResponse>(
      response,
      'Failed to update composer LLM'
    )
  },
}
