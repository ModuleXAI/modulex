// Modified for ModuleX Community.
import { parseDenialEnvelope } from '@/lib/api/limit-error'
import { buildSchemaPreviewParams } from '@/lib/projects/endpoint-schema'
import { getSelectedOrganizationId } from '@/lib/utils/organization'
import type {
  BindingMode,
  CreateEndpointInput,
  CustomDomainCheck,
  CreateProjectInput,
  EndpointCredential,
  EndpointSchemaResponse,
  Project,
  ProjectDetail,
  ProjectEndpoint,
  ProjectErrorCode,
  ProjectExternalUsersResponse,
  ProjectLogsQuery,
  ProjectLogsResponse,
  PinnedArgumentPlaceholder,
  UpdateEndpointInput,
  UpdateProjectInput,
  UpdateVerifierInput,
} from '@/types/projects'

/**
 * A Projects service error. The API returns `{"detail": {"code", "message"}}`,
 * and several flows have to branch on the code rather than the human string —
 * `slug_conflict` belongs on the slug field, `endpoint_name_conflict` on the
 * name field, `custom_domain_conflict` on the domain field. The shared
 * `handleResponse` flattens `detail` to a message only, so Projects keeps its
 * own gate that preserves the code.
 */
export class ProjectApiError extends Error {
  readonly name = 'ProjectApiError'
  readonly status: number
  readonly code: ProjectErrorCode | string | null

  constructor(status: number, code: string | null, message: string) {
    super(message)
    this.status = status
    this.code = code
    Object.setPrototypeOf(this, ProjectApiError.prototype)
  }
}

export function isProjectApiError(error: unknown): error is ProjectApiError {
  return error instanceof ProjectApiError
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}

/**
 * Response gate for /api/projects/*. Billing/quota denials keep their typed
 * `WorkspaceLimitError` (the quota key is "projects"); everything else becomes a
 * `ProjectApiError` carrying the service error code.
 */
async function handleProjectResponse<T>(response: Response, fallback: string): Promise<T> {
  if (!response.ok) {
    const body = await response.json().catch(() => null)

    const denial = parseDenialEnvelope(response, body)
    if (denial) throw denial

    const detail = isRecord(body) ? body.detail : null
    let code: string | null = null
    let message: string | null = null

    if (isRecord(detail)) {
      code = typeof detail.code === 'string' ? detail.code : null
      message = typeof detail.message === 'string' ? detail.message : null
    } else if (typeof detail === 'string') {
      message = detail
    } else if (Array.isArray(detail)) {
      // FastAPI request-validation errors are an array of {loc, msg}.
      message =
        detail
          .map(item => (typeof item === 'string' ? item : ((item as { msg?: string })?.msg ?? null)))
          .filter(Boolean)
          .join('; ') || null
    }

    if (!message && isRecord(body) && typeof body.error === 'string') message = body.error

    throw new ProjectApiError(
      response.status,
      code,
      message || `${fallback} (HTTP ${response.status})`
    )
  }

  if (response.status === 204) return null as T

  /**
   * A path with no route handler does not 404 — it falls through to the App
   * Router and returns the application's HTML shell with a 200. Parsing that
   * throws `Unexpected token '<'`, which reads as a malformed payload rather
   * than a missing route, and a caller that ignores the result sees success.
   * Custom-domain verification shipped broken for exactly this reason.
   */
  const contentType = response.headers.get('content-type') ?? ''
  if (!contentType.includes('json')) {
    throw new ProjectApiError(
      response.status,
      'route_not_found',
      `${fallback}: the request did not reach the API (no route handler for this path)`
    )
  }
  return response.json()
}

function requireOrgId(): string {
  const organizationId = getSelectedOrganizationId()
  if (!organizationId) throw new Error('No organization selected')
  return organizationId
}

function jsonInit(organizationId: string, method: string, body?: unknown): RequestInit {
  return {
    method,
    headers: {
      'Content-Type': 'application/json',
      'X-Organization-ID': organizationId,
    },
    ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
  }
}

function getInit(organizationId: string): RequestInit {
  return { headers: { 'X-Organization-ID': organizationId } }
}

export const projectsAPI = {
  // ==================== Projects ====================

  async list(): Promise<Project[]> {
    const organizationId = requireOrgId()
    const response = await fetch('/api/projects', getInit(organizationId))
    const data = await handleProjectResponse<Project[] | { items: Project[] }>(
      response,
      'Failed to load projects'
    )
    // The backend returns a bare array; tolerate a paginated wrapper too.
    return Array.isArray(data) ? data : (data?.items ?? [])
  },

  async get(projectId: string): Promise<ProjectDetail> {
    const organizationId = requireOrgId()
    const response = await fetch(`/api/projects/${projectId}`, getInit(organizationId))
    return handleProjectResponse<ProjectDetail>(response, 'Failed to load project')
  },

  async create(input: CreateProjectInput): Promise<ProjectDetail> {
    const organizationId = requireOrgId()
    const response = await fetch('/api/projects', jsonInit(organizationId, 'POST', input))
    return handleProjectResponse<ProjectDetail>(response, 'Failed to create project')
  },

  async update(projectId: string, input: UpdateProjectInput): Promise<ProjectDetail> {
    const organizationId = requireOrgId()
    const response = await fetch(
      `/api/projects/${projectId}`,
      jsonInit(organizationId, 'PATCH', input)
    )
    return handleProjectResponse<ProjectDetail>(response, 'Failed to update project')
  },

  async remove(projectId: string): Promise<void> {
    const organizationId = requireOrgId()
    const response = await fetch(`/api/projects/${projectId}`, jsonInit(organizationId, 'DELETE'))
    await handleProjectResponse<unknown>(response, 'Failed to delete project')
  },

  // ==================== Verifier ====================

  async updateVerifier(projectId: string, input: UpdateVerifierInput): Promise<ProjectDetail> {
    const organizationId = requireOrgId()
    const response = await fetch(
      `/api/projects/${projectId}/verifier`,
      jsonInit(organizationId, 'PATCH', input)
    )
    return handleProjectResponse<ProjectDetail>(response, 'Failed to update authentication settings')
  },

  // ==================== Endpoints ====================

  async listEndpoints(projectId: string): Promise<ProjectEndpoint[]> {
    const organizationId = requireOrgId()
    const response = await fetch(
      `/api/projects/${projectId}/endpoints`,
      getInit(organizationId)
    )
    const data = await handleProjectResponse<ProjectEndpoint[] | { items: ProjectEndpoint[] }>(
      response,
      'Failed to load endpoints'
    )
    return Array.isArray(data) ? data : (data?.items ?? [])
  },

  /**
   * Check the project's published DNS. A `ok: false` result is a normal answer,
   * not an error — it carries the per-record `detail` telling the admin what to
   * fix — so it resolves rather than throwing.
   */
  async verifyCustomDomain(projectId: string): Promise<CustomDomainCheck> {
    const organizationId = requireOrgId()
    const response = await fetch(
      `/api/projects/${projectId}/custom-domain/verify`,
      jsonInit(organizationId, 'POST')
    )
    return handleProjectResponse<CustomDomainCheck>(response, 'Failed to check the domain')
  },

  /**
   * The placeholder tokens a pinned argument may carry, with their copy. The
   * runtime resolver derives its vocabulary from this same list, so a token
   * served here always resolves.
   */
  async listPinnedArgumentPlaceholders(): Promise<PinnedArgumentPlaceholder[]> {
    const organizationId = requireOrgId()
    const response = await fetch(
      '/api/projects/pinned-argument-placeholders',
      getInit(organizationId)
    )
    return handleProjectResponse<PinnedArgumentPlaceholder[]>(
      response,
      'Failed to load pinned argument placeholders'
    )
  },

  async createEndpoint(projectId: string, input: CreateEndpointInput): Promise<ProjectEndpoint> {
    const organizationId = requireOrgId()
    const response = await fetch(
      `/api/projects/${projectId}/endpoints`,
      jsonInit(organizationId, 'POST', input)
    )
    return handleProjectResponse<ProjectEndpoint>(response, 'Failed to create endpoint')
  },

  async updateEndpoint(
    projectId: string,
    endpointId: string,
    input: UpdateEndpointInput
  ): Promise<ProjectEndpoint> {
    const organizationId = requireOrgId()
    const response = await fetch(
      `/api/projects/${projectId}/endpoints/${endpointId}`,
      jsonInit(organizationId, 'PATCH', input)
    )
    return handleProjectResponse<ProjectEndpoint>(response, 'Failed to update endpoint')
  },

  async removeEndpoint(projectId: string, endpointId: string): Promise<void> {
    const organizationId = requireOrgId()
    const response = await fetch(
      `/api/projects/${projectId}/endpoints/${endpointId}`,
      jsonInit(organizationId, 'DELETE')
    )
    await handleProjectResponse<unknown>(response, 'Failed to delete endpoint')
  },

  /**
   * The endpoint's live request contract. Errors are meaningful states here:
   * 400 `not_a_workflow_endpoint`, 503 `endpoint_unavailable`.
   */
  async getEndpointSchema(
    projectId: string,
    endpointId: string
  ): Promise<EndpointSchemaResponse> {
    const organizationId = requireOrgId()
    const response = await fetch(
      `/api/projects/${projectId}/endpoints/${endpointId}/schema`,
      getInit(organizationId)
    )
    return handleProjectResponse<EndpointSchemaResponse>(
      response,
      'Failed to load the request schema'
    )
  },

  /**
   * Dry-run contract for a binding that has no endpoint row yet. The pin is
   * dropped for a `live` mode by `buildSchemaPreviewParams` — enforced in one
   * pure, tested place rather than at each call site.
   */
  async previewEndpointSchema(
    projectId: string,
    binding: {
      workflow_id: string
      binding_mode: BindingMode
      pinned_deployment_id?: string | null
    }
  ): Promise<EndpointSchemaResponse> {
    const organizationId = requireOrgId()
    const searchParams = buildSchemaPreviewParams(binding)

    const response = await fetch(
      `/api/projects/${projectId}/endpoints/schema?${searchParams}`,
      getInit(organizationId)
    )
    return handleProjectResponse<EndpointSchemaResponse>(
      response,
      'Failed to load the request schema'
    )
  },

  // ==================== Endpoint credential allowlist ====================

  async listEndpointCredentials(
    projectId: string,
    endpointId: string
  ): Promise<EndpointCredential[]> {
    const organizationId = requireOrgId()
    const response = await fetch(
      `/api/projects/${projectId}/endpoints/${endpointId}/credentials`,
      getInit(organizationId)
    )
    const data = await handleProjectResponse<
      EndpointCredential[] | { items: EndpointCredential[] }
    >(response, 'Failed to load granted credentials')
    return Array.isArray(data) ? data : (data?.items ?? [])
  },

  async grantCredential(
    projectId: string,
    endpointId: string,
    credentialId: string
  ): Promise<void> {
    const organizationId = requireOrgId()
    const response = await fetch(
      `/api/projects/${projectId}/endpoints/${endpointId}/credentials`,
      jsonInit(organizationId, 'POST', { credential_id: credentialId })
    )
    await handleProjectResponse<unknown>(response, 'Failed to grant credential')
  },

  async revokeCredential(
    projectId: string,
    endpointId: string,
    credentialId: string
  ): Promise<void> {
    const organizationId = requireOrgId()
    const response = await fetch(
      `/api/projects/${projectId}/endpoints/${endpointId}/credentials/${credentialId}`,
      jsonInit(organizationId, 'DELETE')
    )
    await handleProjectResponse<unknown>(response, 'Failed to revoke credential')
  },

  // ==================== External users ====================

  async listExternalUsers(
    projectId: string,
    params?: { limit?: number; offset?: number }
  ): Promise<ProjectExternalUsersResponse> {
    const organizationId = requireOrgId()
    const searchParams = new URLSearchParams()
    if (params?.limit !== undefined) searchParams.set('limit', String(params.limit))
    if (params?.offset !== undefined) searchParams.set('offset', String(params.offset))
    const query = searchParams.toString()

    const response = await fetch(
      `/api/projects/${projectId}/external-users${query ? `?${query}` : ''}`,
      getInit(organizationId)
    )
    return handleProjectResponse<ProjectExternalUsersResponse>(
      response,
      'Failed to load external users'
    )
  },

  // ==================== Request logs ====================

  async listLogs(projectId: string, params: ProjectLogsQuery = {}): Promise<ProjectLogsResponse> {
    const organizationId = requireOrgId()
    const searchParams = new URLSearchParams()
    for (const [key, value] of Object.entries(params)) {
      if (value !== undefined && value !== null && value !== '') {
        searchParams.set(key, String(value))
      }
    }
    const query = searchParams.toString()

    const response = await fetch(
      `/api/projects/${projectId}/logs${query ? `?${query}` : ''}`,
      getInit(organizationId)
    )
    return handleProjectResponse<ProjectLogsResponse>(response, 'Failed to load request logs')
  },
}
