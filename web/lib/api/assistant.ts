// Modified for the self-hosted version of ModuleX.

import { publicApi } from '@/lib/backend'
/**
 * Assistant API
 * Client-side API for the agentic Assistant chat (the standard-chat surface).
 * Mirrors `composerAPI` but targets the backend's `/assistant/*` endpoints and
 * uses `chat_id` (composer calls the same UUID `composer_chat_id`). No workflow
 * methods (save / revert / focus) — the assistant has no canvas.
 *
 * Like composerAPI, every JSON op calls the backend DIRECTLY (attaching auth +
 * org headers itself); only the SSE stream goes through a Next.js proxy route
 * because EventSource cannot set custom headers.
 */

import { getCachedAuthToken } from '@/lib/auth/token-cache'
import type {
  AssistantChatDetails,
  AssistantMessagesResponse,
  AssistantChatListResponse,
  AssistantChatResponse,
  AssistantResumeResponse,
  AssistantStatusResponse,
  AssistantCancelResponse,
  AssistantDeleteResponse,
  AssistantSendMessageRequest,
  AssistantLLMConfig,
  UserInputResponse,
} from '@/lib/types/assistant'
import { getSelectedOrganizationId } from '@/lib/utils/organization'
import { parseDenialEnvelope } from '@/lib/api/limit-error'

// Thrown by resumeAssistant so the HITL widget can discriminate the backend's
// 3-layer resume guard: 400 (kind mismatch / llm missing), 403 (different user),
// 409 (concurrent resume), 410 (request already answered/cancelled), 5xx.
export class AssistantResumeError extends Error {
  constructor(
    message: string,
    public readonly status: number,
    public readonly detail?: string
  ) {
    super(message)
    this.name = 'AssistantResumeError'
  }
}

// Thrown by sendMessage so callers can detect the 409 a busy chat returns (a run
// is in flight, or a pending HITL question must be answered first).
export class AssistantSendError extends Error {
  constructor(
    message: string,
    public readonly status: number,
    public readonly detail?: string
  ) {
    super(message)
    this.name = 'AssistantSendError'
  }
}

function backendBase(): string {
  const modulexServerUrl = publicApi()
  if (!modulexServerUrl) {
    throw new Error('Backend URL not configured')
  }
  return modulexServerUrl
}

function authHeaders(token: string, organizationId: string): HeadersInit {
  return {
    'X-Organization-ID': organizationId,
    Authorization: `Bearer ${token}`,
    'Content-Type': 'application/json',
  }
}

async function requireContext(): Promise<{ organizationId: string; token: string }> {
  const organizationId = getSelectedOrganizationId()
  if (!organizationId) {
    throw new Error('No organization selected')
  }
  const token = await getCachedAuthToken()
  if (!token) {
    throw new Error('Not authenticated')
  }
  return { organizationId, token }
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

// Result of a conditional (ETag) GET. `notModified` ⇒ the server answered 304 and
// `data` is null (the caller reuses its cached snapshot); otherwise `data` is the
// fresh body. `etag` is the validator to send back as `If-None-Match` next time.
export interface ConditionalResult<T> {
  data: T | null
  etag: string | null
  notModified: boolean
}

/**
 * Conditional GET with app-level ETag handling.
 *
 * `cache: 'no-store'` bypasses the browser HTTP cache so our manually-set
 * `If-None-Match` is the only validator and a `304` surfaces to JS intact
 * (the default cache mode can swallow the 304 and replay a cached 200). The
 * shared `handleResponse` can't do this — it discards headers and would call
 * `.json()` on a 304's empty body — so conditional reads use this path instead.
 */
async function getConditional<T>(
  url: string,
  token: string,
  organizationId: string,
  etag?: string
): Promise<ConditionalResult<T>> {
  const headers: Record<string, string> = {
    'X-Organization-ID': organizationId,
    Authorization: `Bearer ${token}`,
  }
  if (etag) headers['If-None-Match'] = etag

  const response = await fetch(url, { method: 'GET', cache: 'no-store', headers })

  if (response.status === 304) {
    return { data: null, etag: response.headers.get('etag') ?? etag ?? null, notModified: true }
  }
  if (!response.ok) {
    const errorData = await response.json().catch(() => ({ message: 'Unknown error' }))
    const denial = parseDenialEnvelope(response, errorData)
    if (denial) throw denial
    throw new Error(errorData.message || `HTTP ${response.status}: ${response.statusText}`)
  }
  const data = (await response.json()) as T
  return { data, etag: response.headers.get('etag'), notModified: false }
}

function parseErrorDetail(errorData: unknown, status: number): string {
  const data = errorData as { detail?: unknown; message?: unknown } | null
  if (typeof data?.detail === 'string') return data.detail
  if (typeof data?.message === 'string') return data.message
  return `HTTP ${status}`
}

export const assistantAPI = {
  /**
   * Start a new assistant chat or continue an existing one.
   * POST /assistant/chat — { message, chat_id?, llm? }
   */
  async sendMessage(params: AssistantSendMessageRequest): Promise<AssistantChatResponse> {
    const { organizationId, token } = await requireContext()

    const response = await fetch(`${backendBase()}/assistant/chat`, {
      method: 'POST',
      headers: authHeaders(token, organizationId),
      body: JSON.stringify(params),
    })

    if (response.ok) {
      return response.json()
    }

    const errorData = await response
      .json()
      .catch(() => ({ detail: response.statusText || 'Unknown error' }))
    // A run-admission denial (403/429) carries a structured limit
    // envelope; surface it typed so the catch can roll back the optimistic turn
    // and show the right CTA instead of a generic failed bubble.
    const denial = parseDenialEnvelope(response, errorData)
    if (denial) throw denial
    const detail = parseErrorDetail(errorData, response.status)
    throw new AssistantSendError(detail, response.status, detail)
  },

  /**
   * Get an assistant chat. With `messagesLimit` the response carries the latest N
   * messages plus `messages_page` (for lazy upward pagination); omitted, it
   * returns the full transcript (backward-compatible). `signal` lets the caller
   * abort a superseded detail fetch on a fast chat switch.
   * GET /assistant/chat/{id}?messages_limit=N
   */
  async getChat(
    chatId: string,
    options: { messagesLimit?: number; signal?: AbortSignal } = {}
  ): Promise<AssistantChatDetails> {
    const { organizationId, token } = await requireContext()
    const search = new URLSearchParams()
    if (options.messagesLimit != null) {
      search.set('messages_limit', String(options.messagesLimit))
    }
    const qs = search.toString()
    const response = await fetch(
      `${backendBase()}/assistant/chat/${chatId}${qs ? `?${qs}` : ''}`,
      { method: 'GET', headers: authHeaders(token, organizationId), signal: options.signal }
    )
    return handleResponse<AssistantChatDetails>(response)
  },

  /**
   * Load the page of messages immediately OLDER than `before` (the opaque
   * `next_before` cursor from a prior response). Upward-scroll lazy pagination
   * only. GET /assistant/chat/{id}/messages?before=<cursor>&limit=N
   */
  async getMessages(
    chatId: string,
    params: { before: string; limit?: number; signal?: AbortSignal }
  ): Promise<AssistantMessagesResponse> {
    const { organizationId, token } = await requireContext()
    const search = new URLSearchParams()
    search.set('before', params.before)
    search.set('limit', String(params.limit ?? 30))
    const response = await fetch(
      `${backendBase()}/assistant/chat/${chatId}/messages?${search}`,
      { method: 'GET', headers: authHeaders(token, organizationId), signal: params.signal }
    )
    return handleResponse<AssistantMessagesResponse>(response)
  },

  /**
   * List the requester's assistant chats (user-scoped, cursor-paginated).
   * GET /assistant/chats?limit&cursor
   */
  async listChats(
    params: { limit?: number; cursor?: string | null } = {}
  ): Promise<AssistantChatListResponse> {
    const { organizationId, token } = await requireContext()
    const search = new URLSearchParams()
    search.set('limit', String(params.limit ?? 20))
    if (params.cursor) {
      search.set('cursor', params.cursor)
    }
    const response = await fetch(`${backendBase()}/assistant/chats?${search}`, {
      method: 'GET',
      headers: authHeaders(token, organizationId),
    })
    return handleResponse<AssistantChatListResponse>(response)
  },

  /**
   * Conditional variant of {@link listChats}. Sends the stored `If-None-Match`
   * and surfaces the response ETag + a `304` so React Query can revalidate the
   * chat list cheaply (empty body, stable cached reference) on focus/reconnect.
   * GET /assistant/chats?limit&cursor
   */
  async listChatsConditional(
    params: { limit?: number; cursor?: string | null } = {},
    etag?: string
  ): Promise<ConditionalResult<AssistantChatListResponse>> {
    const { organizationId, token } = await requireContext()
    const search = new URLSearchParams()
    search.set('limit', String(params.limit ?? 20))
    if (params.cursor) {
      search.set('cursor', params.cursor)
    }
    return getConditional<AssistantChatListResponse>(
      `${backendBase()}/assistant/chats?${search}`,
      token,
      organizationId,
      etag
    )
  },

  /**
   * Get assistant chat status — drives load/refocus reconnect branching.
   * GET /assistant/chat/{id}/status
   */
  async getStatus(chatId: string): Promise<AssistantStatusResponse> {
    const { organizationId, token } = await requireContext()
    const response = await fetch(`${backendBase()}/assistant/chat/${chatId}/status`, {
      method: 'GET',
      headers: authHeaders(token, organizationId),
    })
    return handleResponse<AssistantStatusResponse>(response)
  },

  /**
   * Cancel the running assistant operation.
   * POST /assistant/chat/{id}/cancel
   */
  async cancel(chatId: string): Promise<AssistantCancelResponse> {
    const { organizationId, token } = await requireContext()
    const response = await fetch(`${backendBase()}/assistant/chat/${chatId}/cancel`, {
      method: 'POST',
      headers: authHeaders(token, organizationId),
    })
    return handleResponse<AssistantCancelResponse>(response)
  },

  /**
   * Answer an open HITL question. POST /assistant/chat/{id}/resume
   * Backend re-enters the LangGraph thread and returns a FRESH run_id; the
   * caller must close the old EventSource and open a new one on it. `llm` is
   * REQUIRED (the executor rebuilds the model on resume).
   */
  async resumeAssistant(
    chatId: string,
    body: {
      request_id: string
      response: UserInputResponse
      llm: AssistantLLMConfig
    }
  ): Promise<AssistantResumeResponse> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new AssistantResumeError('No organization selected', 0)
    }
    const token = await getCachedAuthToken()
    if (!token) {
      throw new AssistantResumeError('Not authenticated', 0)
    }
    const modulexServerUrl = publicApi()
    if (!modulexServerUrl) {
      throw new AssistantResumeError('Backend URL not configured', 0)
    }

    const response = await fetch(`${modulexServerUrl}/assistant/chat/${chatId}/resume`, {
      method: 'POST',
      headers: authHeaders(token, organizationId),
      body: JSON.stringify(body),
    })

    if (response.ok) {
      return response.json()
    }

    const errorData = await response
      .json()
      .catch(() => ({ detail: response.statusText || 'Unknown error' }))
    const detail = parseErrorDetail(errorData, response.status)
    throw new AssistantResumeError(detail, response.status, detail)
  },

  /**
   * Delete an assistant chat. DELETE /assistant/chat/{id}?permanent=
   */
  async deleteChat(chatId: string, permanent = false): Promise<AssistantDeleteResponse> {
    const { organizationId, token } = await requireContext()
    const params = new URLSearchParams({ permanent: permanent.toString() })
    const response = await fetch(`${backendBase()}/assistant/chat/${chatId}?${params}`, {
      method: 'DELETE',
      headers: authHeaders(token, organizationId),
    })
    return handleResponse<AssistantDeleteResponse>(response)
  },

  /**
   * Open the SSE stream for a run. EventSource can't set headers, so it hits
   * the Next.js proxy route which re-injects auth + org and pipes the backend
   * text/event-stream through. org id rides as a query param.
   */
  createSSEConnection(chatId: string, runId: string): EventSource | null {
    try {
      const organizationId = getSelectedOrganizationId()
      if (!organizationId) {
        console.error('No organization selected for assistant SSE connection')
        return null
      }
      const params = new URLSearchParams({ organization_id: organizationId })
      return new EventSource(`/api/assistant/chat/${chatId}/listen/${runId}?${params}`)
    } catch (error) {
      console.error('Failed to create assistant SSE connection:', error)
      return null
    }
  },
}
