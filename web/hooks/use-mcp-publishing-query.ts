import {
  archiveMcpWorkflowTool,
  attachMcpWorkflow,
  deleteMcpServer,
  deleteMcpWorkflowTool,
  disableMcpBuiltinTool,
  enableMcpBuiltinTool,
  getMcpServer,
  listMcpBuiltinTools,
  listMcpKeys,
  listMcpServers,
  listMcpWorkflowCandidates,
  listMcpWorkflowTools,
  reactivateMcpServer,
  reconcileMcpWorkflowTools,
  restoreMcpWorkflowTool,
  revokeMcpKey,
  revokeMcpServer,
  synchronizeMcpWorkflowTool,
  updateMcpServer,
} from '@/lib/api/mcp-publishing'
import type {
  AttachMcpWorkflowRequest,
  McpBuiltinToolName,
  UpdateMcpServerRequest,
} from '@/types/mcp-publishing'
import { McpApiError } from '@/types/mcp-publishing'
import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from '@tanstack/react-query'
import { canSee, loadStoredOrganization } from '@/components/shell/rail-config'
import { getQueryClient } from '@/lib/query-client'

const SERVER_LIST_STALE_TIME = 30 * 1000
const SERVER_DETAIL_STALE_TIME = 15 * 1000

export const mcpPublishingKeys = {
  all: (organizationId: string) => ['mcp-publishing', organizationId] as const,
  servers: (organizationId: string) =>
    ['mcp-publishing', organizationId, 'servers'] as const,
  server: (organizationId: string, serverId: string) =>
    ['mcp-publishing', organizationId, 'server', serverId] as const,
  keys: (organizationId: string, serverId: string) =>
    ['mcp-publishing', organizationId, 'server', serverId, 'keys'] as const,
  workflowTools: (organizationId: string, serverId: string, includeArchived: boolean) =>
    [
      'mcp-publishing',
      organizationId,
      'server',
      serverId,
      'workflow-tools',
      includeArchived,
    ] as const,
  builtinTools: (organizationId: string, serverId: string) =>
    ['mcp-publishing', organizationId, 'server', serverId, 'builtin-tools'] as const,
  workflowCandidates: (organizationId: string) =>
    ['mcp-publishing', organizationId, 'workflow-candidates'] as const,
}

interface McpQueryGate {
  organizationId: string | null
  enabled: boolean
  canManage: boolean
}

function queryEnabled({ organizationId, enabled, canManage }: McpQueryGate): boolean {
  return Boolean(enabled && organizationId && canManage)
}

function retrySafeRead(failureCount: number, error: unknown): boolean {
  if (
    error instanceof McpApiError &&
    ([401, 403, 404].includes(error.status) ||
      error.code === 'INVALID_CURSOR')
  ) {
    return false
  }
  return failureCount < 2
}

/**
 * Imperatively warm the server list (settings-dialog open wave). Same
 * admin/owner gate the queries enforce — a viewer must trigger no admin
 * endpoint. Best-effort: prefetchQuery never throws.
 */
export function prefetchMcpServers(): void {
  const org = loadStoredOrganization()
  if (!org?.id || !canSee('adminOrOwner', org.role, Boolean(org.slug))) return
  void getQueryClient().prefetchQuery({
    queryKey: mcpPublishingKeys.servers(org.id),
    queryFn: () => listMcpServers(org.id),
    staleTime: SERVER_LIST_STALE_TIME,
    retry: retrySafeRead,
  })
}

export function useMcpServersQuery(gate: McpQueryGate) {
  const organizationId = gate.organizationId
  return useQuery({
    queryKey: mcpPublishingKeys.servers(organizationId ?? 'none'),
    queryFn: () => listMcpServers(organizationId!),
    enabled: queryEnabled(gate),
    staleTime: SERVER_LIST_STALE_TIME,
    refetchOnWindowFocus: true,
    retry: retrySafeRead,
  })
}

export function useMcpWorkflowCandidatesQuery(gate: McpQueryGate) {
  const organizationId = gate.organizationId
  return useInfiniteQuery({
    queryKey: mcpPublishingKeys.workflowCandidates(organizationId ?? 'none'),
    queryFn: ({ pageParam }) =>
      listMcpWorkflowCandidates(organizationId!, {
        limit: 50,
        cursor: pageParam,
      }),
    initialPageParam: null as string | null,
    getNextPageParam: lastPage => lastPage.next_cursor ?? undefined,
    enabled: queryEnabled(gate),
    staleTime: SERVER_DETAIL_STALE_TIME,
    refetchOnMount: 'always',
    refetchOnWindowFocus: true,
    retry: retrySafeRead,
  })
}

export function useMcpServerQuery(gate: McpQueryGate & { serverId: string }) {
  const { organizationId, serverId } = gate
  return useQuery({
    queryKey: mcpPublishingKeys.server(organizationId ?? 'none', serverId),
    queryFn: () => getMcpServer(organizationId!, serverId),
    enabled: queryEnabled(gate) && Boolean(serverId),
    staleTime: SERVER_DETAIL_STALE_TIME,
    refetchOnMount: 'always',
    refetchOnWindowFocus: 'always',
    retry: retrySafeRead,
  })
}

export function useMcpKeysQuery(gate: McpQueryGate & { serverId: string }) {
  const { organizationId, serverId } = gate
  return useQuery({
    queryKey: mcpPublishingKeys.keys(organizationId ?? 'none', serverId),
    queryFn: () => listMcpKeys(organizationId!, serverId),
    enabled: queryEnabled(gate) && Boolean(serverId),
    staleTime: SERVER_DETAIL_STALE_TIME,
    refetchOnMount: 'always',
    refetchOnWindowFocus: true,
    retry: retrySafeRead,
  })
}

export function useMcpWorkflowToolsQuery(
  gate: McpQueryGate & { serverId: string; includeArchived?: boolean }
) {
  const { organizationId, serverId, includeArchived = true } = gate
  return useQuery({
    queryKey: mcpPublishingKeys.workflowTools(
      organizationId ?? 'none',
      serverId,
      includeArchived
    ),
    queryFn: () => listMcpWorkflowTools(organizationId!, serverId, includeArchived),
    enabled: queryEnabled(gate) && Boolean(serverId),
    staleTime: SERVER_DETAIL_STALE_TIME,
    refetchOnMount: 'always',
    refetchOnWindowFocus: 'always',
    retry: retrySafeRead,
  })
}

export function useMcpBuiltinToolsQuery(gate: McpQueryGate & { serverId: string }) {
  const { organizationId, serverId } = gate
  return useQuery({
    queryKey: mcpPublishingKeys.builtinTools(organizationId ?? 'none', serverId),
    queryFn: () => listMcpBuiltinTools(organizationId!, serverId),
    enabled: queryEnabled(gate) && Boolean(serverId),
    staleTime: SERVER_DETAIL_STALE_TIME,
    refetchOnWindowFocus: true,
    retry: retrySafeRead,
  })
}

export async function invalidateServerCollections(
  queryClient: QueryClient,
  organizationId: string,
  serverId: string
) {
  await Promise.all([
    queryClient.invalidateQueries({ queryKey: mcpPublishingKeys.servers(organizationId) }),
    queryClient.invalidateQueries({ queryKey: mcpPublishingKeys.server(organizationId, serverId) }),
    queryClient.invalidateQueries({ queryKey: mcpPublishingKeys.keys(organizationId, serverId) }),
    queryClient.invalidateQueries({
      queryKey: mcpPublishingKeys.workflowTools(organizationId, serverId, true),
    }),
    queryClient.invalidateQueries({
      queryKey: mcpPublishingKeys.builtinTools(organizationId, serverId),
    }),
    queryClient.invalidateQueries({
      queryKey: mcpPublishingKeys.workflowCandidates(organizationId),
    }),
  ])
}

export async function invalidateMcpPublishingAfterDeploymentChange(
  queryClient: QueryClient,
  organizationId: string
) {
  await queryClient.invalidateQueries({
    queryKey: mcpPublishingKeys.all(organizationId),
  })
}

function isAmbiguousMutationFailure(error: unknown): boolean {
  return error instanceof McpApiError && error.status === 0
}

function reconcileAmbiguousMutation(
  error: unknown,
  queryClient: QueryClient,
  organizationId: string,
  serverId: string
) {
  if (!isAmbiguousMutationFailure(error)) return Promise.resolve()
  return invalidateServerCollections(queryClient, organizationId, serverId)
}

async function refetchAfterVersionConflict(
  queryClient: QueryClient,
  organizationId: string,
  serverId: string
) {
  await Promise.all([
    queryClient.refetchQueries({
      queryKey: mcpPublishingKeys.server(organizationId, serverId),
    }),
    queryClient.refetchQueries({
      queryKey: mcpPublishingKeys.workflowTools(
        organizationId,
        serverId,
        true
      ),
    }),
    queryClient.invalidateQueries({
      queryKey: mcpPublishingKeys.servers(organizationId),
    }),
  ])
}

async function refetchAfterAttachConflict(
  queryClient: QueryClient,
  organizationId: string,
  serverId: string
) {
  await Promise.all([
    queryClient.refetchQueries({
      queryKey: mcpPublishingKeys.server(organizationId, serverId),
    }),
    queryClient.refetchQueries({
      queryKey: mcpPublishingKeys.workflowTools(
        organizationId,
        serverId,
        true
      ),
    }),
    queryClient.refetchQueries({
      queryKey: mcpPublishingKeys.workflowCandidates(organizationId),
    }),
    queryClient.invalidateQueries({
      queryKey: mcpPublishingKeys.servers(organizationId),
    }),
  ])
}

function reconcileMutationFailure(
  error: unknown,
  queryClient: QueryClient,
  organizationId: string,
  serverId: string
) {
  if (error instanceof McpApiError && error.code === 'VERSION_CONFLICT') {
    return refetchAfterVersionConflict(
      queryClient,
      organizationId,
      serverId
    )
  }
  return reconcileAmbiguousMutation(
    error,
    queryClient,
    organizationId,
    serverId
  )
}

export function useUpdateMcpServerMutation(organizationId: string, serverId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (payload: UpdateMcpServerRequest) =>
      updateMcpServer(organizationId, serverId, payload),
    onSuccess: () => invalidateServerCollections(queryClient, organizationId, serverId),
    onError: error =>
      reconcileMutationFailure(
        error,
        queryClient,
        organizationId,
        serverId
      ),
  })
}

export function useMcpServerLifecycleMutation(organizationId: string, serverId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (action: 'revoke' | 'reactivate' | 'delete') => {
      if (action === 'revoke') return revokeMcpServer(organizationId, serverId)
      if (action === 'reactivate') return reactivateMcpServer(organizationId, serverId)
      return deleteMcpServer(organizationId, serverId)
    },
    onSuccess: async (_server, action) => {
      if (action === 'delete') {
        queryClient.removeQueries({
          queryKey: mcpPublishingKeys.server(organizationId, serverId),
        })
        await queryClient.invalidateQueries({
          queryKey: mcpPublishingKeys.servers(organizationId),
        })
        await queryClient.invalidateQueries({
          queryKey: mcpPublishingKeys.workflowCandidates(organizationId),
        })
        return
      }
      await invalidateServerCollections(queryClient, organizationId, serverId)
    },
    onError: error => reconcileAmbiguousMutation(error, queryClient, organizationId, serverId),
  })
}

export function useMcpWorkflowToolMutation(organizationId: string, serverId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({
      action,
      toolId,
    }: {
      action: 'synchronize' | 'archive' | 'restore' | 'delete'
      toolId: string
    }) => {
      if (action === 'synchronize') return synchronizeMcpWorkflowTool(organizationId, serverId, toolId)
      if (action === 'archive') return archiveMcpWorkflowTool(organizationId, serverId, toolId)
      if (action === 'restore') return restoreMcpWorkflowTool(organizationId, serverId, toolId)
      return deleteMcpWorkflowTool(organizationId, serverId, toolId)
    },
    onSuccess: () => invalidateServerCollections(queryClient, organizationId, serverId),
    onError: error =>
      reconcileMutationFailure(
        error,
        queryClient,
        organizationId,
        serverId
      ),
  })
}

export function useAttachMcpWorkflowMutation(
  organizationId: string,
  serverId: string
) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (payload: AttachMcpWorkflowRequest) =>
      attachMcpWorkflow(organizationId, serverId, payload),
    onSuccess: () =>
      invalidateServerCollections(queryClient, organizationId, serverId),
    onError: error => {
      if (
        error instanceof McpApiError &&
        error.code === 'TOOL_CONFLICT'
      ) {
        return refetchAfterAttachConflict(
          queryClient,
          organizationId,
          serverId
        )
      }
      return reconcileMutationFailure(
        error,
        queryClient,
        organizationId,
        serverId
      )
    },
  })
}

export function useReconcileMcpWorkflowToolsMutation(
  organizationId: string,
  serverId: string,
  expectedVersion: number
) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () =>
      reconcileMcpWorkflowTools(organizationId, serverId, {
        expected_version: expectedVersion,
      }),
    onSuccess: () => invalidateServerCollections(queryClient, organizationId, serverId),
    onError: error =>
      reconcileMutationFailure(
        error,
        queryClient,
        organizationId,
        serverId
      ),
  })
}

export function useMcpBuiltinToolMutation(organizationId: string, serverId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ toolName, enabled }: { toolName: McpBuiltinToolName; enabled: boolean }) =>
      enabled
        ? enableMcpBuiltinTool(organizationId, serverId, toolName)
        : disableMcpBuiltinTool(organizationId, serverId, toolName),
    onSuccess: () => invalidateServerCollections(queryClient, organizationId, serverId),
    onError: error => reconcileAmbiguousMutation(error, queryClient, organizationId, serverId),
  })
}

export function useRevokeMcpKeyMutation(organizationId: string, serverId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (keyId: string) => revokeMcpKey(organizationId, serverId, keyId),
    onSuccess: () => invalidateServerCollections(queryClient, organizationId, serverId),
    onError: error => reconcileAmbiguousMutation(error, queryClient, organizationId, serverId),
  })
}
