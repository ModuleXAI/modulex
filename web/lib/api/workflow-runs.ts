// Modified for the self-hosted version of ModuleX.

import { publicApi } from '@/lib/backend'
import { getCachedAuthToken } from '@/lib/auth/token-cache'
import { getSelectedOrganizationId } from '@/lib/utils/organization'
import type {
  ListWorkflowRunsParams,
  WorkflowRunListResponse,
  WorkflowRunDetail,
} from '@/types/workflow-runs'

// Generic response handler
async function handleResponse<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const errorData = await response.json().catch(() => ({ detail: 'Unknown error' }))
    throw new Error(errorData.detail || errorData.message || `HTTP ${response.status}: ${response.statusText}`)
  }

  if (response.status === 204) {
    return null as T
  }

  return response.json()
}

export const workflowRunsAPI = {
  /**
   * List workflow runs (org-scoped, newest-first by created_at)
   * GET /workflow-runs
   */
  async getWorkflowRuns(params?: ListWorkflowRunsParams): Promise<WorkflowRunListResponse> {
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

    const queryParams = new URLSearchParams()
    if (params?.workflow_id) queryParams.append('workflow_id', params.workflow_id)
    if (params?.status) queryParams.append('status', params.status)
    if (params?.trigger_type) queryParams.append('trigger_type', params.trigger_type)
    if (params?.limit) queryParams.append('limit', String(params.limit))
    if (params?.offset) queryParams.append('offset', String(params.offset))

    const queryString = queryParams.toString()
    const url = `${modulexServerUrl}/workflow-runs${queryString ? `?${queryString}` : ''}`

    const response = await fetch(url, {
      method: 'GET',
      headers: {
        'X-Organization-ID': organizationId,
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
    })

    return handleResponse<WorkflowRunListResponse>(response)
  },

  /**
   * Get a single workflow run with full detail (incl. input/output snapshots)
   * GET /workflow-runs/{id}
   */
  async getWorkflowRun(id: string): Promise<WorkflowRunDetail> {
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

    const response = await fetch(`${modulexServerUrl}/workflow-runs/${id}`, {
      method: 'GET',
      headers: {
        'X-Organization-ID': organizationId,
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
    })

    return handleResponse<WorkflowRunDetail>(response)
  },
}
