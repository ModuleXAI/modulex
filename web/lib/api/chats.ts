// Modified for the self-hosted version of ModuleX.

import { publicApi } from '@/lib/backend'
import type { Chat } from '@/lib/types'
import type { Model } from '@/lib/types/models'
import { getCachedAuthToken } from '@/lib/auth/token-cache'
import { getCookie } from '@/lib/utils/cookies'
import { getSelectedOrganizationId } from '@/lib/utils/organization'
import { parseDenialEnvelope } from '@/lib/api/limit-error'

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

export type ChatsListResponse = Record<string, Chat[]>

export interface ChatMessage {
  id: string
  chat_id: string
  role: 'human' | 'ai' | 'user' | 'assistant' | 'system'
  content: string | any[] | Record<string, any>
  workflow?: Record<string, any> | null
  run_id?: string
  running_status?: 'running' | 'completed' | 'error' | 'cancelled'
  created_at: string
  updated_at: string
  deleted_at?: string
}

export interface ChatMessagesResponse {
  messages: ChatMessage[]
}

export interface ChatDetails {
  id: string
  title: string
  is_private: boolean
  creator_id: string
  folder?: string
  running_id?: string | null
  created_at: string
  updated_at: string
}

export const chatsAPI = {
  /**
   * Get a specific chat's details
   * GET /chats/{chatId}
   */
  async getChat(chatId: string): Promise<ChatDetails> {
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

    const response = await fetch(`${modulexServerUrl}/chats/${chatId}`, {
      method: 'GET',
      headers: {
        'X-Organization-ID': organizationId,
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
    })

    return handleResponse<ChatDetails>(response)
  },

  /**
   * List all chats for the current organization
   * Returns both regular chats and pinned chats
   * Auth is handled by the Next.js API route which proxies to ${modulexServerUrl}/chats
   */
  async list(): Promise<ChatsListResponse> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const response = await fetch('/api/chats', {
      method: 'GET',
      headers: {
        'X-Organization-ID': organizationId,
      },
    })

    return handleResponse<ChatsListResponse>(response)
  },

  /**
   * Get messages for a specific chat
   * Auth is handled by the Next.js API route which proxies to ${modulexServerUrl}/chats/${chatId}/messages
   */
  async getMessages(chatId: string): Promise<ChatMessagesResponse> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const response = await fetch(`/api/chats/${chatId}/messages`, {
      method: 'GET',
      headers: {
        'X-Organization-ID': organizationId,
      },
    })

    return handleResponse<ChatMessagesResponse>(response)
  },

  /**
   * Create SSE connection to listen for chat updates
   * Returns an EventSource instance
   * Auth is handled by the Next.js API route which proxies to ${modulexServerUrl}/chats/stream
   *
   * Note: EventSource doesn't support custom headers, so we pass organization ID as query param
   */
  createSSEConnection(): EventSource | null {
    try {
      const organizationId = getSelectedOrganizationId()
      if (!organizationId) {
        console.error('No organization selected for SSE connection')
        return null
      }

      // EventSource doesn't support custom headers, so we use query params
      const params = new URLSearchParams({
        organization_id: organizationId,
      })

      const eventSource = new EventSource(`/api/chats/stream?${params}`)

      return eventSource
    } catch (error) {
      console.error('Failed to create SSE connection:', error)
      return null
    }
  },

  /**
   * Create SSE connection to listen for running workflow updates
   * Returns an EventSource instance
   * Auth is handled by the Next.js API route which proxies to ${modulexServerUrl}/workflows/listen/${runningId}
   *
   * Note: EventSource doesn't support custom headers, so we pass organization ID as query param
   */
  createWorkflowSSEConnection(runningId: string): EventSource | null {
    try {
      const organizationId = getSelectedOrganizationId()
      if (!organizationId) {
        console.error('No organization selected for workflow SSE connection')
        return null
      }

      // EventSource doesn't support custom headers, so we use query params
      const params = new URLSearchParams({
        organization_id: organizationId,
      })

      const eventSource = new EventSource(`/api/workflows/listen/${runningId}?${params}`)

      return eventSource
    } catch (error) {
      console.error('Failed to create workflow SSE connection:', error)
      return null
    }
  },

  /**
   * Delete a chat
   * DELETE /chats/{chatId}
   */
  async deleteChat(chatId: string): Promise<void> {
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

    const response = await fetch(`${modulexServerUrl}/chats/${chatId}`, {
      method: 'DELETE',
      headers: {
        'X-Organization-ID': organizationId,
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
    })

    await handleResponse<void>(response)
  },

  /**
   * Update chat privacy (is_private)
   * PATCH /chats/{chatId}
   */
  async updateChatPrivacy(chatId: string, isPrivate: boolean): Promise<void> {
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

    const response = await fetch(`${modulexServerUrl}/chats/${chatId}`, {
      method: 'PATCH',
      headers: {
        'X-Organization-ID': organizationId,
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        is_private: isPrivate,
      }),
    })

    await handleResponse<void>(response)
  },

  /**
   * Move chat to a folder
   * PATCH /chats/{chatId}
   */
  async moveChatToFolder(chatId: string, folder: string): Promise<void> {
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

    const response = await fetch(`${modulexServerUrl}/chats/${chatId}`, {
      method: 'PATCH',
      headers: {
        'X-Organization-ID': organizationId,
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        folder,
      }),
    })

    await handleResponse<void>(response)
  },

  /**
   * Send a message to a chat
   * POST /chats/{chatId}/messages
   */
  async sendMessage(chatId: string, content: string): Promise<{ running_id?: string }> {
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

    const response = await fetch(`${modulexServerUrl}/chats/${chatId}/messages`, {
      method: 'POST',
      headers: {
        'X-Organization-ID': organizationId,
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        content,
        role: 'human',
      }),
    })

    return handleResponse<{ running_id?: string }>(response)
  },

  /**
   * Run a workflow with LLM or workflow configuration
   * POST /workflows/run
   *
   * Supports two modes:
   * 1. LLM mode: When model is selected but no workflow
   * 2. Workflow mode: When workflow is selected
   */
  async runWorkflow(params: {
    chatId: string | null
    message: string
    selectedModel?: Model | null
    selectedWorkflow?: { id: string; input?: Record<string, any> } | null
    workflowInput?: Record<string, any>
    isPrivate?: boolean
    knowledgeConfig?: { credential_id: string; provider_type: string } | null
  }): Promise<{
    status: string
    run_id: string
    thread_id: string
    chat_id: string
    stream: boolean
    workflow_name: string
    workflow_version: string
    workflow_source: string
    human_message: ChatMessage
    ai_message: ChatMessage
    message: string
  }> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    // Use custom token cache (faster, proactive refresh)
    const { getCachedAuthToken } = await import('@/lib/auth/token-cache')
    const token = await getCachedAuthToken()

    if (!token) {
      throw new Error('Not authenticated')
    }

    const modulexServerUrl = publicApi()
    if (!modulexServerUrl) {
      throw new Error('Backend URL not configured')
    }

    const { chatId, message, selectedModel, selectedWorkflow, workflowInput, isPrivate, knowledgeConfig } = params

    let requestBody: any

    // Mode 1: Workflow selected
    if (selectedWorkflow) {
      requestBody = {
        workflow_id: selectedWorkflow.id,
        config: {
          thread_id: chatId, // null for new chat, chatId for existing chat
        },
      }

      // Only include input if there are modified fields
      if (workflowInput && Object.keys(workflowInput).length > 0) {
        requestBody.input = workflowInput
      }
    }
    // Mode 2: Model selected (LLM workflow)
    else if (selectedModel) {
      requestBody = {
        llm: {
          integration_name: selectedModel.integration_name,
          provider_id: selectedModel.provider_id,
          model_id: selectedModel.id,
        },
        input: {
          messages: [
            {
              role: 'human',
              content: message,
            },
          ],
        },
        config: {
          thread_id: chatId, // null for new chat, chatId for existing chat
        },
      }

      // Add knowledge_config if selected
      if (knowledgeConfig) {
        requestBody.knowledge_config = {
          credential_id: knowledgeConfig.credential_id,
          provider_type: knowledgeConfig.provider_type,
        }
      }
    } else {
      throw new Error('Either a model or workflow must be selected')
    }

    // Add is_private flag if starting a new chat
    if (chatId === null && isPrivate) {
      requestBody.is_private = true
    }

    const response = await fetch(`${modulexServerUrl}/workflows/run`, {
      method: 'POST',
      headers: {
        'X-Organization-ID': organizationId,
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(requestBody),
    })

    return handleResponse<{
      status: string
      run_id: string
      thread_id: string
      chat_id: string
      stream: boolean
      workflow_name: string
      workflow_version: string
      workflow_source: string
      human_message: ChatMessage
      ai_message: ChatMessage
      message: string
    }>(response)
  },

  /**
   * Update chat title
   * PATCH /chats/{chatId}
   */
  async updateChatTitle(chatId: string, title: string): Promise<void> {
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

    const response = await fetch(`${modulexServerUrl}/chats/${chatId}`, {
      method: 'PATCH',
      headers: {
        'X-Organization-ID': organizationId,
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        title,
      }),
    })

    await handleResponse<void>(response)
  },

  /**
   * Resume a paused workflow
   * POST /workflows/resume/{threadId}
   */
  async resumeWorkflow(
    threadId: string,
    resumeValue: any,
    workflow?: { id?: string; schema?: any },
    runId?: string
  ): Promise<{
    status: string
    run_id: string
    thread_id: string
    message: string
  }> {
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

    const requestBody: any = {
      resume_value: resumeValue,
    }

    // Add run_id if provided
    if (runId) {
      requestBody.run_id = runId
    }

    // Add workflow_id or workflow schema
    if (workflow?.id) {
      requestBody.workflow_id = workflow.id
    } else if (workflow?.schema) {
      requestBody.workflow = workflow.schema
    }

    const response = await fetch(`${modulexServerUrl}/workflows/resume/${threadId}`, {
      method: 'POST',
      headers: {
        'X-Organization-ID': organizationId,
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(requestBody),
    })

    return handleResponse<{
      status: string
      run_id: string
      thread_id: string
      message: string
    }>(response)
  },
}
