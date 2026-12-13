// Modified for the self-hosted version of ModuleX.

import { publicApi } from '@/lib/backend'
import { getCachedAuthToken } from '@/lib/auth/token-cache'
import type { BuilderDetailsResponse } from '@/lib/drafts/types'
import { getSelectedOrganizationId } from '@/lib/utils/organization'
import { parseDenialEnvelope } from '@/lib/api/limit-error'
import { SERVER_WORKFLOW_LAYOUT_ENABLED } from '@/lib/workflow/layout-feature'
import {
  diagnosticsFromPayload,
  type WorkflowDiagnostic,
} from '@/lib/workflow/container-diagnostics'

export class WorkflowApiError extends Error {
  constructor(
    message: string,
    public readonly diagnostics: WorkflowDiagnostic[],
    public readonly status?: number,
    public readonly code?: string,
    public readonly callers: string[] = [],
  ) {
    super(message)
    this.name = 'WorkflowApiError'
  }
}

async function handleResponse<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const errorData = await response.json().catch(() => ({ message: 'Unknown error' }))
    const denial = parseDenialEnvelope(response, errorData)
    if (denial) throw denial
    throw new WorkflowApiError(
      errorData.message || errorData.error || (typeof errorData.detail === 'string' ? errorData.detail : undefined) || `HTTP ${response.status}: ${response.statusText}`,
      diagnosticsFromPayload(errorData),
      response.status,
      typeof errorData.code === 'string' ? errorData.code : undefined,
      Array.isArray(errorData.callers) ? errorData.callers.filter((caller: unknown): caller is string => typeof caller === 'string') : [],
    )
  }

  if (response.status === 204) {
    return null as T
  }

  return response.json()
}

export interface WorkflowSchema {
  metadata: {
    name: string
    description?: string
    version?: string
    tags?: string[]
    author?: string
  }
  config?: {
    recursion_limit?: number
    enable_checkpointing?: boolean
    checkpointer_type?: string
    stream_mode?: string
    enable_subgraph_streaming?: boolean
  }
  state_schema: {
    fields: Record<string, any>
  }
  nodes: Array<{
    id: string
    type: string
    name?: string
    description?: string
    enabled?: boolean // Default: true - When false, the node is disabled and skipped during execution
    x: number
    y: number
    parent_id?: string | null
    port_orientation?: 'horizontal' | 'vertical' | string
    render_height?: number | null
    config?: Record<string, unknown>
    llm_config?: any
    agent_config?: any
    tool_config?: any
    function_config?: any
    transformer_config?: any
    /** @deprecated Pre-split routing config. Read-only. */
    conditional_config?: any
    if_else_config?: any
    llm_router_config?: any
    /** The LoopConfig itself — one level shallower than the pre-split nesting. */
    loop_config?: any
    interrupt_config?: any
    guardrails_config?: any
    knowledge_config?: any
    files_config?: any
    sub_workflow_config?: any
    manual_trigger_config?: any
    schedule_trigger_config?: any
    webhook_trigger_config?: any
    api_trigger_config?: any
    evaluator_config?: any
    wait_config?: any
    memory_config?: any
    note_config?: any
    response_config?: any
  }>
  edges: Array<{
    source: string
    target: string | null
    source_port?: string
    condition?: any
    route_map?: Record<string, string>
  }>
  entry_point: string
  // Persisted position of the synthetic START node. Optional: absent on legacy
  // workflows, which derive the position until the user first drags START.
  // Flat/top-level, ReactFlow-native — maps 1:1 onto the __start__ node's position.
  start_position?: { x: number; y: number }
}

export interface Workflow {
  id: string
  name: string
  description?: string
  version?: string
  category?: string
  status?: string
  visibility?: string
  tags?: string[]
  input?: Record<string, any>
  config?: Record<string, any>
  workflow_schema?: WorkflowSchema
  creator_id?: string
  organization_id?: string
  live_deployment_id?: string | null
  created_at: string
  updated_at: string
}

// Deployment types
export interface Deployment {
  id: string
  workflow_id: string
  name: string
  description?: string
  version: string
  deployment_note?: string
  deployed_by?: string
  created_at: string
  is_live: boolean
  schema_image_url?: string
  trigger_registrations?: TriggerRegistrations
}

export interface TriggerRegistrations {
  created: string[]
  updated: string[]
  deactivated: string[]
  webhooks_created: string[]
}

export interface WebhookTriggerRuntime {
  trigger_node_id: string
  url: string
  signing_secret: string
  signature_algorithm: string
  is_active: boolean
  call_count: number
  rejected_count: number
  last_called_at: string | null
}

export interface WorkflowWebhooksResponse {
  triggers: WebhookTriggerRuntime[]
}

export interface RotateWebhookResponse {
  url: string
  signing_secret: string
  rotated: true
}

export interface DeploymentDetail extends Deployment {
  workflow_schema: WorkflowSchema
  input: Record<string, any>
  config: Record<string, any>
}

export interface DeploymentListResponse {
  deployments: Deployment[]
  total: number
  limit: number
  offset: number
}

export interface DeployRequest {
  deployment_note?: string
  schema_image_url?: string
}

export interface ActivateDeploymentResponse {
  success: boolean
  message: string
  deployment_id: string
  previous_live_deployment_id?: string
}

export interface DeleteDeploymentResponse {
  success: boolean
  message: string
  deleted_deployment_id: string
  was_live: boolean
  new_live_deployment_id?: string
}

export interface DeactivateDeploymentResponse {
  success: boolean
  message: string
  previous_live_deployment_id: string
}

export interface WorkflowsListResponse {
  workflows: Workflow[]
  total: number
  page: number
  page_size: number
  total_pages: number
}

export interface CreateWorkflowInput {
  workflow_schema: WorkflowSchema
  input?: Record<string, any>
  category?: string
  status?: 'active' | 'inactive' | 'draft'
  visibility?: 'private' | 'organization' | 'public'
  config?: {
    thread_id?: string | null
    recursion_limit?: number
  }
  stream?: boolean
}

export interface WorkflowLayoutRequest {
  mode?: 'full' | 'incremental'
  measured_heights?: Record<string, number>
  measured_widths?: Record<string, number>
  persist?: boolean
}

export interface WorkflowLayoutResponse {
  workflow_id: string
  mode: 'full' | 'incremental'
  positions: Record<string, { x: number; y: number }>
  container_sizes: Record<string, { width: number; height: number }>
  moved: number
  persisted: boolean
  edit_version: number
}

export const workflowsAPI = {
  async layoutWorkflow(
    workflowId: string,
    request: WorkflowLayoutRequest = {},
  ): Promise<WorkflowLayoutResponse> {
    if (!SERVER_WORKFLOW_LAYOUT_ENABLED) {
      throw new Error('Server workflow layout is disabled')
    }

    const organizationId = getSelectedOrganizationId()
    if (!organizationId) throw new Error('No organization selected')
    const token = await getCachedAuthToken()
    if (!token) throw new Error('Not authenticated')
    const modulexServerUrl = publicApi()
    if (!modulexServerUrl) throw new Error('Backend URL not configured')

    const response = await fetch(`${modulexServerUrl}/workflows/${workflowId}/layout`, {
      method: 'POST',
      headers: {
        'X-Organization-ID': organizationId,
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(request),
    })

    return handleResponse<WorkflowLayoutResponse>(response)
  },

  /**
   * Create a new workflow with full schema
   * POST /workflows
   */
  async createWorkflow(input: CreateWorkflowInput): Promise<Workflow> {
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

    const response = await fetch(`${modulexServerUrl}/workflows`, {
      method: 'POST',
      headers: {
        'X-Organization-ID': organizationId,
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        workflow_schema: input.workflow_schema,
        input: input.input || {},
        category: input.category || 'Uncategorized',
        status: input.status || 'active',
        visibility: input.visibility || 'organization',
        config: input.config || { thread_id: null },
        stream: input.stream ?? true,
      }),
    })

    const workflow = await handleResponse<Workflow>(response)

    return workflow
  },

  /**
   * Update a workflow
   * PUT /workflows/{workflowId}
   */
  async updateWorkflow(workflowId: string, updates: Partial<Workflow>): Promise<Workflow> {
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

    const response = await fetch(`${modulexServerUrl}/workflows/${workflowId}`, {
      method: 'PUT',
      headers: {
        'X-Organization-ID': organizationId,
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(updates),
    })

    const workflow = await handleResponse<Workflow>(response)

    return workflow
  },

  /**
   * Delete a workflow
   * DELETE /workflows/{workflowId}
   */
  async deleteWorkflow(workflowId: string): Promise<void> {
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

    const response = await fetch(`${modulexServerUrl}/workflows/${workflowId}`, {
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
   * Run a workflow with full schema (not workflow_id)
   * POST /workflows/run
   * This is used by the workflow builder to test workflows without saving them
   *
   * The run-admission gate runs BEFORE any run row, so a denied start returns a
   * 403/429 with NO run_id and opens no stream. That non-OK response is
   * surfaced as a thrown `WorkspaceLimitError` (via handleResponse); the resolved
   * value below is therefore the SUCCESS shape only — `run_id` is always present
   * on a fulfilled promise. Callers must catch `WorkspaceLimitError` and must not
   * read `run_id` / open SSE on the denied path.
   */
  async runWithSchema(params: {
    workflow: WorkflowSchema
    input: Record<string, any>
    config?: {
      thread_id?: string | null
    }
    stream?: boolean
    /**
     * Stamp the resulting workflow_runs row with this workflow id so the run
     * shows in that workflow's Runs panel. Attribution ONLY — the provided
     * `workflow` schema still runs (this does NOT load from DB, unlike the
     * `workflow_id` database-mode field). Omit for new/unsaved canvases.
     */
    attribution_workflow_id?: string
    trigger_node_id?: string
  }): Promise<{
    status: string
    run_id: string
    thread_id: string
    stream: boolean
    workflow_name: string
    workflow_version: string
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

    const response = await fetch(`${modulexServerUrl}/workflows/run`, {
      method: 'POST',
      headers: {
        'X-Organization-ID': organizationId,
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({
        workflow: params.workflow,
        input: params.input,
        config: params.config || { thread_id: null },
        stream: params.stream ?? true,
        ephemeral: true,
        ...(params.attribution_workflow_id
          ? { attribution_workflow_id: params.attribution_workflow_id }
          : {}),
        ...(params.trigger_node_id ? { trigger_node_id: params.trigger_node_id } : {}),
      }),
    })

    return handleResponse(response)
  },

  async getWebhooks(workflowId: string): Promise<WorkflowWebhooksResponse> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) throw new Error('No organization selected')
    const token = await getCachedAuthToken()
    if (!token) throw new Error('Not authenticated')
    const modulexServerUrl = publicApi()
    if (!modulexServerUrl) throw new Error('Backend URL not configured')

    const response = await fetch(`${modulexServerUrl}/workflows/${workflowId}/webhooks`, {
      headers: {
        'X-Organization-ID': organizationId,
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
    })
    return handleResponse<WorkflowWebhooksResponse>(response)
  },

  async rotateWebhook(workflowId: string, triggerNodeId: string): Promise<RotateWebhookResponse> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) throw new Error('No organization selected')
    const token = await getCachedAuthToken()
    if (!token) throw new Error('Not authenticated')
    const modulexServerUrl = publicApi()
    if (!modulexServerUrl) throw new Error('Backend URL not configured')

    const response = await fetch(
      `${modulexServerUrl}/workflows/${workflowId}/webhooks/${encodeURIComponent(triggerNodeId)}/rotate`,
      {
        method: 'POST',
        headers: {
          'X-Organization-ID': organizationId,
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
      },
    )
    return handleResponse<RotateWebhookResponse>(response)
  },

  /**
   * Stop a running workflow
   * POST /workflows/cancel/{runId}
   */
  async stopRun(runId: string): Promise<{ status: string; message: string }> {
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

    const response = await fetch(`${modulexServerUrl}/workflows/cancel/${runId}`, {
      method: 'POST',
      headers: {
        'X-Organization-ID': organizationId,
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
    })

    return handleResponse(response)
  },

  /**
   * Resume a paused/interrupted workflow
   * POST /workflows/resume/{threadId}
   */
  async resumeWorkflow(
    threadId: string,
    resumeValue: any,
    workflow?: WorkflowSchema,
    runId?: string
  ): Promise<{
    status: string
    run_id: string
    thread_id: string
    stream: boolean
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
      stream: true,
      ephemeral: true,
    }

    // Add run_id if provided
    if (runId) {
      requestBody.run_id = runId
    }

    // Add workflow schema (for workflow builder, we always use schema not workflow_id)
    if (workflow) {
      requestBody.workflow = workflow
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

    return handleResponse(response)
  },

  /**
   * Get workflow builder details (functions and transformers)
   * GET /workflows/builder/details
   * Returns node types (functions and transformers) available for the workflow builder.
   *
   * CACHING: owned by React Query via hooks/use-builder-details.ts — org-scoped key,
   * SWR posture. This method is a plain fetcher; it holds no cache of its own (the old
   * org-blind module singleton was retired so one org's catalog can't leak to another).
   */
  async getBuilderDetails(params?: {
    node_type?: 'function' | 'transformer'
    category?: string
  }): Promise<BuilderDetailsResponse> {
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

    // Build query params
    const queryParams = new URLSearchParams()
    if (params?.node_type) {
      queryParams.append('node_type', params.node_type)
    }
    if (params?.category) {
      queryParams.append('category', params.category)
    }

    const queryString = queryParams.toString()
    const url = `${modulexServerUrl}/workflows/builder/details${queryString ? `?${queryString}` : ''}`

    const response = await fetch(url, {
      method: 'GET',
      headers: {
        'X-Organization-ID': organizationId,
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
    })

    return handleResponse(response)
  },

  // ============================================
  // Deployment API Methods
  // ============================================

  /**
   * Deploy a workflow
   * POST /workflows/{workflowId}/deploy
   */
  async deployWorkflow(workflowId: string, request?: DeployRequest): Promise<Deployment> {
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

    const response = await fetch(`${modulexServerUrl}/workflows/${workflowId}/deploy`, {
      method: 'POST',
      headers: {
        'X-Organization-ID': organizationId,
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(request || {}),
    })

    const deployment = await handleResponse<Deployment>(response)

    return deployment
  },

  /**
   * List deployments for a workflow
   * GET /workflows/{workflowId}/deployments
   */
  async listDeployments(
    workflowId: string,
    params?: { limit?: number; offset?: number }
  ): Promise<DeploymentListResponse> {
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
    if (params?.limit) queryParams.append('limit', params.limit.toString())
    if (params?.offset) queryParams.append('offset', params.offset.toString())

    const queryString = queryParams.toString()
    const url = `${modulexServerUrl}/workflows/${workflowId}/deployments${queryString ? `?${queryString}` : ''}`

    const response = await fetch(url, {
      method: 'GET',
      headers: {
        'X-Organization-ID': organizationId,
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
    })

    return handleResponse<DeploymentListResponse>(response)
  },

  /**
   * Get deployment detail
   * GET /workflows/{workflowId}/deployments/{deploymentId}
   */
  async getDeployment(workflowId: string, deploymentId: string): Promise<DeploymentDetail> {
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

    const response = await fetch(`${modulexServerUrl}/workflows/${workflowId}/deployments/${deploymentId}`, {
      method: 'GET',
      headers: {
        'X-Organization-ID': organizationId,
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
    })

    return handleResponse<DeploymentDetail>(response)
  },

  /**
   * Activate a deployment (rollback)
   * PUT /workflows/{workflowId}/deployments/{deploymentId}/activate
   */
  async activateDeployment(
    workflowId: string,
    deploymentId: string
  ): Promise<ActivateDeploymentResponse> {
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
      `${modulexServerUrl}/workflows/${workflowId}/deployments/${deploymentId}/activate`,
      {
        method: 'PUT',
        headers: {
          'X-Organization-ID': organizationId,
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
      }
    )

    const result = await handleResponse<ActivateDeploymentResponse>(response)

    return result
  },

  /**
   * Deactivate live deployment
   * DELETE /workflows/{workflowId}/deployments/live
   */
  async deactivateLiveDeployment(workflowId: string): Promise<DeactivateDeploymentResponse> {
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

    const response = await fetch(`${modulexServerUrl}/workflows/${workflowId}/deployments/live`, {
      method: 'DELETE',
      headers: {
        'X-Organization-ID': organizationId,
        'Authorization': `Bearer ${token}`,
        'Content-Type': 'application/json',
      },
    })

    const result = await handleResponse<DeactivateDeploymentResponse>(response)

    return result
  },

  /**
   * Delete a deployment
   * DELETE /workflows/{workflowId}/deployments/{deploymentId}
   */
  async deleteDeployment(
    workflowId: string,
    deploymentId: string
  ): Promise<DeleteDeploymentResponse> {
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
      `${modulexServerUrl}/workflows/${workflowId}/deployments/${deploymentId}`,
      {
        method: 'DELETE',
        headers: {
          'X-Organization-ID': organizationId,
          'Authorization': `Bearer ${token}`,
          'Content-Type': 'application/json',
        },
      }
    )

    const result = await handleResponse<DeleteDeploymentResponse>(response)

    return result
  },
}
