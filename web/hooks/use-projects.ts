'use client'

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { projectsAPI } from '@/lib/api/projects'
import { useAppOrganization } from '@/hooks/use-app-organization'
import type {
  BindingMode,
  CreateEndpointInput,
  CreateProjectInput,
  ProjectLogsQuery,
  UpdateEndpointInput,
  UpdateProjectInput,
  UpdateVerifierInput,
} from '@/types/projects'

/**
 * Org-scoped Projects cache. The root key is 'projects', so the canonical
 * org-switch purge (a keep-list) evicts every entry here automatically — no
 * registration needed.
 *
 * SWR posture throughout (short staleTime + revalidate on mount/focus): a
 * revisit paints the cached snapshot instantly while a write on any surface
 * refreshes the rest.
 */
export const projectsKeys = {
  all: ['projects'] as const,
  list: (orgId: string | null) => [...projectsKeys.all, orgId] as const,
  detail: (orgId: string | null, projectId: string) =>
    [...projectsKeys.all, orgId, 'detail', projectId] as const,
  endpoints: (orgId: string | null, projectId: string) =>
    [...projectsKeys.all, orgId, 'endpoints', projectId] as const,
  endpointCredentials: (orgId: string | null, projectId: string, endpointId: string) =>
    [...projectsKeys.all, orgId, 'endpoint-credentials', projectId, endpointId] as const,
  endpointSchema: (orgId: string | null, projectId: string, endpointId: string) =>
    [...projectsKeys.all, orgId, 'endpoint-schema', projectId, endpointId] as const,
  // The pin is part of the key only when the mode actually sends it, so toggling
  // pinned → live → pinned reuses the same two entries instead of minting a
  // third that carries a pin the request never included.
  endpointSchemaPreview: (
    orgId: string | null,
    projectId: string,
    workflowId: string,
    bindingMode: BindingMode,
    pinnedDeploymentId: string | null
  ) =>
    [
      ...projectsKeys.all,
      orgId,
      'endpoint-schema-preview',
      projectId,
      workflowId,
      bindingMode,
      bindingMode === 'pinned' ? pinnedDeploymentId : null,
    ] as const,
  pinnedArgumentPlaceholders: (orgId: string | null) =>
    [...projectsKeys.all, orgId, 'pinned-argument-placeholders'] as const,
  externalUsers: (orgId: string | null, projectId: string, page: number) =>
    [...projectsKeys.all, orgId, 'external-users', projectId, page] as const,
  logs: (orgId: string | null, projectId: string, query: ProjectLogsQuery) =>
    [...projectsKeys.all, orgId, 'logs', projectId, query] as const,
}

const LIST_STALE_MS = 30 * 1000

// ==================== Queries ====================

export function useProjects() {
  const { organizationId, isLoading: isOrgLoading } = useAppOrganization()
  const query = useQuery({
    queryKey: projectsKeys.list(organizationId),
    queryFn: () => projectsAPI.list(),
    enabled: !!organizationId,
    staleTime: LIST_STALE_MS,
    refetchOnMount: true,
    refetchOnWindowFocus: true,
  })

  return {
    projects: query.data ?? EMPTY_PROJECTS,
    // Org resolution counts as loading so a cold mount shows the skeleton, not
    // a one-frame empty state before the org id is known.
    loading: query.isLoading || isOrgLoading,
    error: (query.error as Error | null) ?? null,
    refetch: query.refetch,
  }
}

const EMPTY_PROJECTS: never[] = []

export function useProject(projectId: string | null) {
  const { organizationId } = useAppOrganization()
  return useQuery({
    queryKey: projectsKeys.detail(organizationId, projectId ?? ''),
    queryFn: () => projectsAPI.get(projectId as string),
    enabled: !!organizationId && !!projectId,
    staleTime: LIST_STALE_MS,
    refetchOnMount: true,
  })
}

export function useProjectEndpoints(projectId: string | null) {
  const { organizationId } = useAppOrganization()
  return useQuery({
    queryKey: projectsKeys.endpoints(organizationId, projectId ?? ''),
    queryFn: () => projectsAPI.listEndpoints(projectId as string),
    enabled: !!organizationId && !!projectId,
    staleTime: LIST_STALE_MS,
    refetchOnMount: true,
  })
}

export function useEndpointCredentials(
  projectId: string | null,
  endpointId: string | null,
  enabled = true
) {
  const { organizationId } = useAppOrganization()
  return useQuery({
    queryKey: projectsKeys.endpointCredentials(organizationId, projectId ?? '', endpointId ?? ''),
    queryFn: () => projectsAPI.listEndpointCredentials(projectId as string, endpointId as string),
    enabled: enabled && !!organizationId && !!projectId && !!endpointId,
    staleTime: LIST_STALE_MS,
  })
}

/**
 * The placeholder tokens a pinned argument may carry, with the copy the picker
 * shows. Server-owned so a token added backend-side appears without a frontend
 * change — and so the picker can never offer one the resolver would refuse.
 *
 * Effectively static, so it is cached for the session rather than revalidated
 * on every dialog open.
 */
export function usePinnedArgumentPlaceholders(enabled = true) {
  const { organizationId } = useAppOrganization()
  return useQuery({
    queryKey: projectsKeys.pinnedArgumentPlaceholders(organizationId),
    queryFn: () => projectsAPI.listPinnedArgumentPlaceholders(),
    enabled: enabled && !!organizationId,
    staleTime: Infinity,
  })
}

/**
 * The endpoint's live request contract.
 *
 * `retry: false` because the two interesting outcomes are deterministic states,
 * not transient faults: 400 `not_a_workflow_endpoint` and 503
 * `endpoint_unavailable` (no live deployment). Retrying either just doubles the
 * wait before the UI can explain what is going on.
 *
 * Kept short-lived — a `live`-bound endpoint's contract changes on redeploy with
 * no edit to the endpoint itself.
 */
export function useEndpointSchema(
  projectId: string | null,
  endpointId: string | null,
  enabled = true
) {
  const { organizationId } = useAppOrganization()
  return useQuery({
    queryKey: projectsKeys.endpointSchema(organizationId, projectId ?? '', endpointId ?? ''),
    queryFn: () => projectsAPI.getEndpointSchema(projectId as string, endpointId as string),
    enabled: enabled && !!organizationId && !!projectId && !!endpointId,
    staleTime: 30 * 1000,
    refetchOnMount: true,
    retry: false,
  })
}

/**
 * Dry-run contract for a draft binding, so the create dialog shows the same
 * thing the edit dialog does.
 *
 * Disabled until the binding is actually answerable — a `pinned` mode with no
 * deployment chosen would be a guaranteed 400 (`deployment_required`), so the UI
 * asks for the deployment instead of round-tripping for the error.
 */
export function useEndpointSchemaPreview(
  projectId: string | null,
  binding: {
    workflowId: string | null
    bindingMode: BindingMode
    pinnedDeploymentId: string | null
  },
  enabled = true
) {
  const { organizationId } = useAppOrganization()
  const { workflowId, bindingMode, pinnedDeploymentId } = binding
  const answerable =
    !!workflowId && (bindingMode !== 'pinned' || !!pinnedDeploymentId)

  return useQuery({
    queryKey: projectsKeys.endpointSchemaPreview(
      organizationId,
      projectId ?? '',
      workflowId ?? '',
      bindingMode,
      pinnedDeploymentId
    ),
    queryFn: () =>
      projectsAPI.previewEndpointSchema(projectId as string, {
        workflow_id: workflowId as string,
        binding_mode: bindingMode,
        pinned_deployment_id: pinnedDeploymentId,
      }),
    enabled: enabled && !!organizationId && !!projectId && answerable,
    staleTime: 30 * 1000,
    refetchOnMount: true,
    retry: false,
  })
}

export const EXTERNAL_USERS_PAGE_SIZE = 50

export function useProjectExternalUsers(projectId: string | null, page = 0) {
  const { organizationId } = useAppOrganization()
  return useQuery({
    queryKey: projectsKeys.externalUsers(organizationId, projectId ?? '', page),
    queryFn: () =>
      projectsAPI.listExternalUsers(projectId as string, {
        limit: EXTERNAL_USERS_PAGE_SIZE,
        offset: page * EXTERNAL_USERS_PAGE_SIZE,
      }),
    enabled: !!organizationId && !!projectId,
    staleTime: LIST_STALE_MS,
    refetchOnMount: true,
  })
}

export const LOGS_PAGE_SIZE = 50

/**
 * Request logs. Shorter staleTime than the rest: in-flight rows come back as
 * `status_class: "pending"` and settle into a real class, so a revisit should
 * revalidate rather than paint a stale outcome.
 */
export function useProjectLogs(projectId: string | null, query: ProjectLogsQuery) {
  const { organizationId } = useAppOrganization()
  return useQuery({
    queryKey: projectsKeys.logs(organizationId, projectId ?? '', query),
    queryFn: () => projectsAPI.listLogs(projectId as string, query),
    enabled: !!organizationId && !!projectId,
    staleTime: 15 * 1000,
    refetchOnMount: true,
  })
}

// ==================== Mutations ====================

function useProjectInvalidation() {
  const queryClient = useQueryClient()
  const { organizationId } = useAppOrganization()

  return {
    invalidateList: () =>
      queryClient.invalidateQueries({ queryKey: projectsKeys.list(organizationId) }),
    invalidateDetail: (projectId: string) =>
      queryClient.invalidateQueries({ queryKey: projectsKeys.detail(organizationId, projectId) }),
    invalidateEndpoints: (projectId: string) =>
      queryClient.invalidateQueries({ queryKey: projectsKeys.endpoints(organizationId, projectId) }),
    invalidateEndpointCredentials: (projectId: string, endpointId: string) =>
      queryClient.invalidateQueries({
        queryKey: projectsKeys.endpointCredentials(organizationId, projectId, endpointId),
      }),
  }
}

export function useCreateProject() {
  const { invalidateList } = useProjectInvalidation()
  return useMutation({
    // The create dialog handles the projects quota denial itself, with the
    // resource label and a soft nav into the billing settings dialog. Without
    // this opt-out the global CTA fires too, stacking a vaguer duplicate toast
    // on top of the specific one.
    meta: { skipGlobalDenialCta: true },
    mutationFn: (input: CreateProjectInput) => projectsAPI.create(input),
    onSuccess: () => {
      invalidateList()
    },
  })
}

export function useUpdateProject(projectId: string) {
  const { invalidateList, invalidateDetail } = useProjectInvalidation()
  return useMutation({
    mutationFn: (input: UpdateProjectInput) => projectsAPI.update(projectId, input),
    onSuccess: () => {
      invalidateDetail(projectId)
      invalidateList()
    },
  })
}

export function useDeleteProject() {
  const { invalidateList } = useProjectInvalidation()
  return useMutation({
    mutationFn: (projectId: string) => projectsAPI.remove(projectId),
    onSuccess: () => {
      invalidateList()
    },
  })
}

export function useUpdateVerifier(projectId: string) {
  const { invalidateDetail } = useProjectInvalidation()
  return useMutation({
    mutationFn: (input: UpdateVerifierInput) => projectsAPI.updateVerifier(projectId, input),
    onSuccess: () => {
      invalidateDetail(projectId)
    },
  })
}

/**
 * Press Verify. Invalidates the project detail because a passing check moves the
 * status to `verifying` server-side; the returned check itself is the record
 * diagnosis and belongs to the caller, not the cache.
 */
export function useVerifyCustomDomain(projectId: string) {
  const { invalidateDetail } = useProjectInvalidation()
  return useMutation({
    mutationFn: () => projectsAPI.verifyCustomDomain(projectId),
    onSuccess: () => {
      invalidateDetail(projectId)
    },
  })
}

export function useCreateEndpoint(projectId: string) {
  const { invalidateEndpoints } = useProjectInvalidation()
  return useMutation({
    mutationFn: (input: CreateEndpointInput) => projectsAPI.createEndpoint(projectId, input),
    onSuccess: () => {
      invalidateEndpoints(projectId)
    },
  })
}

export function useUpdateEndpoint(projectId: string) {
  const { invalidateEndpoints } = useProjectInvalidation()
  return useMutation({
    mutationFn: ({ endpointId, input }: { endpointId: string; input: UpdateEndpointInput }) =>
      projectsAPI.updateEndpoint(projectId, endpointId, input),
    onSuccess: () => {
      invalidateEndpoints(projectId)
    },
  })
}

export function useDeleteEndpoint(projectId: string) {
  const { invalidateEndpoints } = useProjectInvalidation()
  return useMutation({
    mutationFn: (endpointId: string) => projectsAPI.removeEndpoint(projectId, endpointId),
    onSuccess: () => {
      invalidateEndpoints(projectId)
    },
  })
}

export function useGrantCredential(projectId: string, endpointId: string) {
  const { invalidateEndpointCredentials } = useProjectInvalidation()
  return useMutation({
    mutationFn: (credentialId: string) =>
      projectsAPI.grantCredential(projectId, endpointId, credentialId),
    onSuccess: () => {
      invalidateEndpointCredentials(projectId, endpointId)
    },
  })
}

export function useRevokeCredential(projectId: string, endpointId: string) {
  const { invalidateEndpointCredentials } = useProjectInvalidation()
  return useMutation({
    mutationFn: (credentialId: string) =>
      projectsAPI.revokeCredential(projectId, endpointId, credentialId),
    onSuccess: () => {
      invalidateEndpointCredentials(projectId, endpointId)
    },
  })
}
