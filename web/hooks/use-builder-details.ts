'use client'

import { useCallback } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { workflowsAPI } from '@/lib/api/workflows'
import { getQueryClient } from '@/lib/query-client'
import { useAppOrganization } from '@/hooks/use-app-organization'
import { getSelectedOrganizationId } from '@/lib/utils/organization'
import type {
  BuilderDetailsResponse,
  Provider,
  ToolDefinition,
  BuilderDetail,
  NodeTypes,
  ConditionOperatorDefinition,
} from '@/lib/drafts/types'
import { CANONICAL_OPERATORS } from '@/lib/workflow/routing-node'

export const builderDetailsKeys = {
  all: ['builder-details'] as const,
  list: (orgId: string | null) => [...builderDetailsKeys.all, orgId] as const,
}

const EMPTY_PROVIDERS: Provider[] = []
const EMPTY_TOOLS: ToolDefinition[] = []
const EMPTY_DETAILS: BuilderDetail[] = []

// Pure derivations of the builder-details snapshot, shared by the hook (memoized
// getters) and any imperative caller. Safe defaults when the snapshot is absent —
// these mirror the getters the retired Zustand store exposed, byte for byte.
export function providersOf(d: BuilderDetailsResponse | null): Provider[] {
  return d?.node_types?.llm?.providers || d?.node_types?.agent?.providers || EMPTY_PROVIDERS
}
export function availableToolsOf(d: BuilderDetailsResponse | null): ToolDefinition[] {
  return (
    d?.node_types?.tool?.available_tools || d?.node_types?.agent?.available_tools || EMPTY_TOOLS
  )
}
export function functionsOf(d: BuilderDetailsResponse | null): BuilderDetail[] {
  return d?.node_types?.function?.functions || EMPTY_DETAILS
}
export function transformersOf(d: BuilderDetailsResponse | null): BuilderDetail[] {
  return d?.node_types?.transformer?.operations || EMPTY_DETAILS
}
export function nodeTypesOf(d: BuilderDetailsResponse | null): NodeTypes | null {
  return d?.node_types || null
}
/**
 * The comparison-operator palette for an `if_else` node, resolved across the
 * three successive states of the backend: pre-split (only `conditional`),
 * post-split (both), and post-cleanup (`conditional` deleted). Operators are
 * the only thing the inspectors consume from that entry, and `if_else` is
 * where they live from the split onward — reading them only from `conditional`
 * would work today and break the day it is removed.
 */
export function conditionOperatorsOf(
  d: BuilderDetailsResponse | null
): ConditionOperatorDefinition[] {
  return (
    d?.node_types?.if_else?.condition_operators ??
    d?.node_types?.conditional?.condition_operators ??
    CANONICAL_OPERATORS
  )
}

const builderDetailsQueryFn = () => workflowsAPI.getBuilderDetails()

/**
 * Org-scoped builder details (provider/tool/function/transformer catalogs), owned by
 * React Query — the single authority shared by the canvas, node palette, and inspectors.
 * Replaces the session-long module singleton in workflows.ts + the init-once Zustand
 * store: the org-scoped key handles the org-switch reset the store's listener used to do,
 * with no risk of serving one org's catalog to another. SWR posture so a revisit paints
 * the cached catalog instantly while still revalidating.
 */
export function useBuilderDetails() {
  const { organizationId, isLoading: isOrgLoading } = useAppOrganization()
  const query = useQuery<BuilderDetailsResponse>({
    queryKey: builderDetailsKeys.list(organizationId),
    queryFn: builderDetailsQueryFn,
    enabled: !!organizationId,
    staleTime: 60 * 60 * 1000,
    gcTime: 24 * 60 * 60 * 1000,
    refetchOnMount: true,
    refetchOnWindowFocus: false,
    refetchOnReconnect: true,
  })

  const builderDetails = query.data ?? null
  const getProviders = useCallback(() => providersOf(builderDetails), [builderDetails])
  const getAvailableTools = useCallback(() => availableToolsOf(builderDetails), [builderDetails])
  const getFunctions = useCallback(() => functionsOf(builderDetails), [builderDetails])
  const getTransformers = useCallback(() => transformersOf(builderDetails), [builderDetails])
  const getNodeTypes = useCallback(() => nodeTypesOf(builderDetails), [builderDetails])
  const getConditionOperators = useCallback(
    () => conditionOperatorsOf(builderDetails),
    [builderDetails]
  )

  return {
    ...query,
    builderDetails,
    loading: query.isLoading || isOrgLoading,
    error: (query.error as Error | null) ?? null,
    getProviders,
    getAvailableTools,
    getFunctions,
    getTransformers,
    getNodeTypes,
    getConditionOperators,
  }
}

/**
 * Imperatively warm the builder details so the node dock is ready the moment the
 * lazy canvas chunk mounts. Replaces the store's initialize() warm in the builder layout.
 */
export function prefetchBuilderDetails(): void {
  const orgId = getSelectedOrganizationId()
  if (!orgId) return
  void getQueryClient().prefetchQuery({
    queryKey: builderDetailsKeys.list(orgId),
    queryFn: builderDetailsQueryFn,
    staleTime: 60 * 60 * 1000,
  })
}

/** Invalidate the builder details catalog (e.g. after an admin catalog change). */
export function invalidateBuilderDetails(): void {
  void getQueryClient().invalidateQueries({ queryKey: builderDetailsKeys.all })
}

/** Hook form of invalidateBuilderDetails. */
export function useInvalidateBuilderDetails() {
  const queryClient = useQueryClient()
  return () => queryClient.invalidateQueries({ queryKey: builderDetailsKeys.all })
}
