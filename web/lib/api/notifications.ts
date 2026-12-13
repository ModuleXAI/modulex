// Modified for the self-hosted version of ModuleX.

import { publicApi } from '@/lib/backend'
import { createClientHeaders } from '@/lib/auth/client-utils'
import type {
  NotificationResponse,
  AcceptInvitationResponse,
  RejectInvitationResponse,
  NotificationErrorResponse,
} from '@/types/notification'
import { getSelectedOrganizationId } from '@/lib/utils/organization'

const modulexServerUrl = publicApi()

/**
 * Error thrown for a non-2xx notifications/invitations response. `.message`
 * stays exactly what callers relied on before (the string `detail`, or
 * `detail.message`); `.code` and `.status` are added so richer callers (the
 * accept-invitation page) can branch on the backend's `{ message, code }`
 * seat-limit shape without re-parsing.
 */
export class ApiError extends Error {
  readonly status: number
  readonly code?: string

  constructor(message: string, options: { status: number; code?: string }) {
    super(message)
    this.name = 'ApiError'
    this.status = options.status
    this.code = options.code
  }
}

async function handleResponse<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const errorData = await response.json().catch(() => ({ detail: 'Unknown error' })) as NotificationErrorResponse
    const detail = errorData.detail
    const message = typeof detail === 'string'
      ? detail
      : detail?.message || `HTTP ${response.status}`
    const code = typeof detail === 'object' && detail ? detail.code : undefined
    throw new ApiError(message, { status: response.status, code })
  }
  return response.json()
}

export async function fetchNotifications(): Promise<NotificationResponse> {
  const organizationId = getSelectedOrganizationId()
  const headers = await createClientHeaders({ organizationId: organizationId || undefined })

  const response = await fetch(`${modulexServerUrl}/notifications`, {
    method: 'GET',
    headers,
  })

  return handleResponse<NotificationResponse>(response)
}

export async function acceptInvitation(invitationId: string): Promise<AcceptInvitationResponse> {
  const headers = await createClientHeaders({ includeOrganization: false })

  const response = await fetch(`${modulexServerUrl}/auth/invitations/${invitationId}/accept`, {
    method: 'POST',
    headers,
  })

  return handleResponse<AcceptInvitationResponse>(response)
}

export async function rejectInvitation(invitationId: string): Promise<RejectInvitationResponse> {
  const headers = await createClientHeaders({ includeOrganization: false })

  const response = await fetch(`${modulexServerUrl}/auth/invitations/${invitationId}/reject`, {
    method: 'POST',
    headers,
  })

  return handleResponse<RejectInvitationResponse>(response)
}
