// Modified for the self-hosted version of ModuleX.

import { publicApi } from '@/lib/backend'
/**
 * Composer API
 * Client-side API for Composer chat operations in workflow builder
 */

import { getCachedAuthToken } from '@/lib/auth/token-cache'
import type {
  ComposerChatDetails,
  ComposerChatListResponse,
  ComposerChatResponse,
  ComposerFocusResponse,
  ComposerResumeResponse,
  ComposerSaveResponse,
  ComposerRevertResponse,
  ComposerStatusResponse,
  ComposerCancelResponse,
  ComposerDeleteResponse,
  ComposerSendMessageRequest,
  ComposerLLMConfig,
  UserInputResponse,
} from '@/lib/types/composer'
import { getSelectedOrganizationId } from '@/lib/utils/organization'
import { parseDenialEnvelope } from '@/lib/api/limit-error'

// Thrown by resumeComposer so callers can discriminate 400/403/409/410/5xx
// against backend resume-guard rules (request_id mismatch, user mismatch, CAS-delete race).
export class ComposerResumeError extends Error {
  constructor(
    message: string,
    public readonly status: number,
    public readonly detail?: string
  ) {
    super(message)
    this.name = 'ComposerResumeError'
  }
}

// Thrown by sendMessage so callers can discriminate the 409 a busy chat returns
// (a pending HITL interrupt must be answered before a new message is accepted)
// from a generic failure. The shared handleResponse loses the status code.
export class ComposerSendError extends Error {
  constructor(
    message: string,
    public readonly status: number,
    public readonly detail?: string
  ) {
    super(message)
    this.name = 'ComposerSendError'
  }
}

async function handleResponse<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const errorData = await response.json().catch(() => ({ message: 'Unknown error' }))
    const denial = parseDenialEnvelope(response, errorData)
    if (denial) throw denial
    throw new Error(errorData.message || `HTTP ${response.status}: ${response.statusText}`)
  }

  if (response.status === 204) {
    return null as T
  }

  return response.json()
}

export const composerAPI = {
  /**
   * Send a message to start a new session or continue an existing one
   * POST /composer/chat
   *
   * @param params - Either workflow_id (new session) or composer_chat_id (continue)
   */
  async sendMessage(params: ComposerSendMessageRequest): Promise<ComposerChatResponse> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const token = await getCachedAuthToken()
    if (!token) {
      throw new Error('Not authenticated')
    }

    const modulexServerUrl = publicApi()
    if (!modulexServerUrl) {
      throw new Error('Backend URL not configured')
    }

    const response = await fetch(`${modulexServerUrl}/composer/chat`, {
      method: 'POST',
      headers: {
        'X-Organization-ID': organizationId,
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(params),
    })

    if (response.ok) {
      return response.json()
    }

    // Preserve the status so callers can detect a 409 (chat has a pending
    // interrupt) and route the user to answer it before retrying.
    const errorData = await response
      .json()
      .catch(() => ({ detail: response.statusText || 'Unknown error' }))
    // A run-admission denial (403/429) carries a structured limit
    // envelope; surface it as WorkspaceLimitError so the catch site can roll back
    // the optimistic turn and show the right CTA instead of a red error bubble.
    const denial = parseDenialEnvelope(response, errorData)
    if (denial) throw denial
    const detail =
      typeof errorData?.detail === 'string'
        ? errorData.detail
        : typeof errorData?.message === 'string'
          ? errorData.message
          : `HTTP ${response.status}`
    throw new ComposerSendError(detail, response.status, detail)
  },

  /**
   * Get chat details with all messages
   * GET /composer/chat/{id}
   */
  async getChat(composerChatId: string): Promise<ComposerChatDetails> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const token = await getCachedAuthToken()
    if (!token) {
      throw new Error('Not authenticated')
    }

    const modulexServerUrl = publicApi()
    if (!modulexServerUrl) {
      throw new Error('Backend URL not configured')
    }

    const response = await fetch(`${modulexServerUrl}/composer/chat/${composerChatId}`, {
      method: 'GET',
      headers: {
        'X-Organization-ID': organizationId,
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
    })

    return handleResponse<ComposerChatDetails>(response)
  },

  /**
   * List the requester's composer chats (user-scoped, Track B).
   * GET /composer/chats
   *
   * Chats are user-scoped (not workflow-scoped).
   * Cursor-paginated: pass the previous page's `next_cursor` (an ISO
   * timestamp string) to continue. `next_cursor: null` = end of list.
   */
  async listChats(params: { limit?: number; cursor?: string | null } = {}): Promise<ComposerChatListResponse> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const token = await getCachedAuthToken()
    if (!token) {
      throw new Error('Not authenticated')
    }

    const modulexServerUrl = publicApi()
    if (!modulexServerUrl) {
      throw new Error('Backend URL not configured')
    }

    const search = new URLSearchParams()
    search.set('limit', String(params.limit ?? 20))
    if (params.cursor) {
      search.set('cursor', params.cursor)
    }

    const response = await fetch(`${modulexServerUrl}/composer/chats?${search}`, {
      method: 'GET',
      headers: {
        'X-Organization-ID': organizationId,
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
    })

    return handleResponse<ComposerChatListResponse>(response)
  },

  /**
   * Set or clear focus on a chat (Track B).
   * PATCH /composer/chat/{id}/focus
   *
   * The ONLY way to change focus. Pass null to unfocus. The body key MUST be
   * present — omitting it triggers 400; only `null` clears focus.
   *
   *   404 — chat or workflow not found, or workflow not in user's org
   *   400 — workflow_id is missing from body, or non-null and not a UUID
   */
  async setFocus(
    composerChatId: string,
    workflowId: string | null
  ): Promise<ComposerFocusResponse> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const token = await getCachedAuthToken()
    if (!token) {
      throw new Error('Not authenticated')
    }

    const modulexServerUrl = publicApi()
    if (!modulexServerUrl) {
      throw new Error('Backend URL not configured')
    }

    const response = await fetch(
      `${modulexServerUrl}/composer/chat/${composerChatId}/focus`,
      {
        method: 'PATCH',
        headers: {
          'X-Organization-ID': organizationId,
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ workflow_id: workflowId }),
      }
    )

    return handleResponse<ComposerFocusResponse>(response)
  },

  /**
   * Save workflow changes.
   * POST /composer/chat/{id}/save
   *
   * Track B: body is optional. Omit to save the chat's focused workflow
   * (single-workflow UX); pass `{ workflow_id }` to disambiguate when the
   * chat has touched multiple workflows. Backend returns 400 if the chat
   * is unfocused AND no workflow_id is provided.
   */
  async saveChanges(
    composerChatId: string,
    options: { workflowId?: string } = {}
  ): Promise<ComposerSaveResponse> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const token = await getCachedAuthToken()
    if (!token) {
      throw new Error('Not authenticated')
    }

    const modulexServerUrl = publicApi()
    if (!modulexServerUrl) {
      throw new Error('Backend URL not configured')
    }

    const response = await fetch(`${modulexServerUrl}/composer/chat/${composerChatId}/save`, {
      method: 'POST',
      headers: {
        'X-Organization-ID': organizationId,
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(options.workflowId ? { workflow_id: options.workflowId } : {}),
    })

    return handleResponse<ComposerSaveResponse>(response)
  },

  /**
   * Revert workflow changes to snapshot state.
   * POST /composer/chat/{id}/revert
   *
   * Same body shape as saveChanges — see that method's docstring.
   */
  async revertChanges(
    composerChatId: string,
    options: { workflowId?: string } = {}
  ): Promise<ComposerRevertResponse> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const token = await getCachedAuthToken()
    if (!token) {
      throw new Error('Not authenticated')
    }

    const modulexServerUrl = publicApi()
    if (!modulexServerUrl) {
      throw new Error('Backend URL not configured')
    }

    const response = await fetch(`${modulexServerUrl}/composer/chat/${composerChatId}/revert`, {
      method: 'POST',
      headers: {
        'X-Organization-ID': organizationId,
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(options.workflowId ? { workflow_id: options.workflowId } : {}),
    })

    return handleResponse<ComposerRevertResponse>(response)
  },

  /**
   * Get composer chat status
   * GET /composer/chat/{id}/status
   */
  async getStatus(composerChatId: string): Promise<ComposerStatusResponse> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const token = await getCachedAuthToken()
    if (!token) {
      throw new Error('Not authenticated')
    }

    const modulexServerUrl = publicApi()
    if (!modulexServerUrl) {
      throw new Error('Backend URL not configured')
    }

    const response = await fetch(`${modulexServerUrl}/composer/chat/${composerChatId}/status`, {
      method: 'GET',
      headers: {
        'X-Organization-ID': organizationId,
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
    })

    return handleResponse<ComposerStatusResponse>(response)
  },

  /**
   * Cancel a running composer operation
   * POST /composer/chat/{id}/cancel
   */
  async cancel(composerChatId: string): Promise<ComposerCancelResponse> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const token = await getCachedAuthToken()
    if (!token) {
      throw new Error('Not authenticated')
    }

    const modulexServerUrl = publicApi()
    if (!modulexServerUrl) {
      throw new Error('Backend URL not configured')
    }

    const response = await fetch(`${modulexServerUrl}/composer/chat/${composerChatId}/cancel`, {
      method: 'POST',
      headers: {
        'X-Organization-ID': organizationId,
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
    })

    return handleResponse<ComposerCancelResponse>(response)
  },

  /**
   * Resume a composer run that paused on a user_input_request (HITL).
   * POST /composer/chat/{id}/resume
   *
   * Backend re-enters the LangGraph thread with Command(resume=response) and
   * keeps streaming on the existing SSE channel. On non-200, throws
   * ComposerResumeError so the widget can render distinct UI per status:
   *   400 — body validation (response.kind !== request.kind, or llm missing)
   *   403 — user mismatch (different user than the one who triggered the question)
   *   409 — concurrency guard (another resume already in flight)
   *   410 — request expired or mismatched (CAS-delete race lost)
   *   5xx — server error
   */
  async resumeComposer(
    composerChatId: string,
    body: {
      request_id: string
      response: UserInputResponse
      llm: ComposerLLMConfig
    }
  ): Promise<ComposerResumeResponse> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new ComposerResumeError('No organization selected', 0)
    }

    const token = await getCachedAuthToken()
    if (!token) {
      throw new ComposerResumeError('Not authenticated', 0)
    }

    const modulexServerUrl = publicApi()
    if (!modulexServerUrl) {
      throw new ComposerResumeError('Backend URL not configured', 0)
    }

    const response = await fetch(`${modulexServerUrl}/composer/chat/${composerChatId}/resume`, {
      method: 'POST',
      headers: {
        'X-Organization-ID': organizationId,
        Authorization: `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(body),
    })

    if (response.ok) {
      return response.json()
    }

    const errorData = await response
      .json()
      .catch(() => ({ detail: response.statusText || 'Unknown error' }))
    const detail =
      typeof errorData?.detail === 'string'
        ? errorData.detail
        : typeof errorData?.message === 'string'
          ? errorData.message
          : `HTTP ${response.status}`
    throw new ComposerResumeError(detail, response.status, detail)
  },

  /**
   * Delete a composer chat
   * DELETE /composer/chat/{id}
   */
  async deleteChat(composerChatId: string, permanent = false): Promise<ComposerDeleteResponse> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const token = await getCachedAuthToken()
    if (!token) {
      throw new Error('Not authenticated')
    }

    const modulexServerUrl = publicApi()
    if (!modulexServerUrl) {
      throw new Error('Backend URL not configured')
    }

    const params = new URLSearchParams({ permanent: permanent.toString() })
    const response = await fetch(
      `${modulexServerUrl}/composer/chat/${composerChatId}?${params}`,
      {
        method: 'DELETE',
        headers: {
          'X-Organization-ID': organizationId,
          Authorization: `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
      }
    )

    return handleResponse<ComposerDeleteResponse>(response)
  },

  /**
   * Create SSE connection to listen for composer updates
   * EventSource doesn't support custom headers, so we use Next.js API route as proxy
   *
   * @param composerChatId - The composer chat ID
   * @param runId - The run ID for the current operation
   */
  createSSEConnection(composerChatId: string, runId: string): EventSource | null {
    try {
      const organizationId = getSelectedOrganizationId()
      if (!organizationId) {
        console.error('No organization selected for composer SSE connection')
        return null
      }

      const params = new URLSearchParams({
        organization_id: organizationId,
      })

      const eventSource = new EventSource(
        `/api/composer/chat/${composerChatId}/listen/${runId}?${params}`
      )

      return eventSource
    } catch (error) {
      console.error('Failed to create composer SSE connection:', error)
      return null
    }
  },
}
