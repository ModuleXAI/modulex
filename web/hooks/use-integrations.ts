// Modified for the self-hosted version of ModuleX.
'use client'

import { useCallback } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { getQueryClient } from '@/lib/query-client'
import { useAppOrganization } from '@/hooks/use-app-organization'
import { getSelectedOrganizationId } from '@/lib/utils/organization'

// Re-homed from the retired stores/integrations-store.ts. Consumers cast the list to
// their own local types, so this only needs to be structurally faithful.
export interface IntegrationAction {
  name: string
  display_name?: string
  description: string
  parameters?: Record<
    string,
    { type: string; description?: string; required?: boolean; default?: unknown }
  >
}

export interface Integration {
  name: string
  display_name: string
  description: string
  logo?: string
  app_url?: string
  docs_url?: string
  categories?: string[]
  integration_type: 'tool' | 'llm_provider'
  version?: string
  status?: string
  recommended?: boolean
  actions?: IntegrationAction[]
  auth_schemas?: Array<{
    auth_type: string
    display_name?: string
    description?: string
    setup_environment_variables?: unknown[]
    setup_instructions?: string[]
    oauth_config?: unknown
    required_scopes?: string[]
    important_notes?: string[]
  }>
}

export type IntegrationType = 'tool' | 'llm_provider'

export const integrationsKeys = {
  all: ['integrations'] as const,
  list: (orgId: string | null) => [...integrationsKeys.all, orgId] as const,
}

// Matches the key the browse/[tool] route page already uses, so the inline browse-grid
// detail and the route page share one tool-detail cache.
export const INTEGRATION_TOOL_KEY = 'integration-tool'
export const integrationToolKey = (orgId: string | null, name: string) =>
  [INTEGRATION_TOOL_KEY, orgId, name] as const

const EMPTY: Integration[] = []

async function fetchIntegrations(orgId: string): Promise<Integration[]> {
  const params = new URLSearchParams({
    paginate: 'false',
    include_details: 'true',
    organization_id: orgId,
  })
  const res = await fetch(`/api/integrations/browse?${params.toString()}`, { cache: 'no-store' })
  if (!res.ok) throw new Error('Failed to fetch integrations')
  const data = await res.json()
  return Array.isArray(data) ? data : (data.integrations ?? [])
}

/**
 * Org-scoped integrations browse list, owned by React Query — the single authority
 * shared by the browse grid, the credential/node dialogs, and the assistant action
 * cards. Replaces the Zustand integrations-store (localStorage SWR + window listeners)
 * with the standard reactive-org-id + SWR posture; the org-scoped key handles the
 * org-switch reset the store's listeners used to do.
 */
export function useIntegrations() {
  const { organizationId, isLoading: isOrgLoading } = useAppOrganization()
  const query = useQuery<Integration[]>({
    queryKey: integrationsKeys.list(organizationId),
    queryFn: () => fetchIntegrations(organizationId as string),
    enabled: !!organizationId,
    staleTime: 60 * 60 * 1000,
    gcTime: 24 * 60 * 60 * 1000,
    refetchOnMount: true,
    refetchOnWindowFocus: true,
    refetchOnReconnect: true,
  })
  const integrations = query.data ?? EMPTY
  const getByName = useCallback(
    (name: string) => integrations.find((i) => i.name === name),
    [integrations]
  )
  return {
    ...query,
    integrations,
    loading: query.isLoading || isOrgLoading,
    error: (query.error as Error | null) ?? null,
    getByName,
  }
}

/**
 * Fetch a single integration's full detail. Branches by integration_type to the
 * matching endpoint and unwraps the {tool}/{provider} envelope. The 'tool' case
 * matches the browse/[tool] route page exactly, so both populate one shared cache.
 * Pass the same workspace as the query key. The API checks membership for every request.
 */
export async function fetchIntegrationToolDetail(
  name: string,
  type?: IntegrationType,
  organizationId: string | null = getSelectedOrganizationId()
): Promise<unknown> {
  if (!organizationId) throw new Error('Select a workspace first')
  const base =
    type === 'llm_provider'
      ? `/api/integrations/llm-providers/${encodeURIComponent(name)}`
      : `/api/integrations/tools/${encodeURIComponent(name)}`
  const res = await fetch(base, {
    headers: { 'Content-Type': 'application/json', 'X-Organization-ID': organizationId },
    cache: 'no-store',
  })
  if (!res.ok) throw new Error(`Failed to load integration (${res.status})`)
  const data = await res.json()
  if (data && typeof data === 'object') {
    if ('tool' in data) return (data as { tool: unknown }).tool
    if ('provider' in data) return (data as { provider: unknown }).provider
  }
  return data
}

/**
 * Single integration's detail, keyed ['integration-tool', orgId, name] — shared by the
 * browse grid inline detail AND the browse/[tool] route page (one cache).
 */
export function useIntegrationToolDetail(name: string | null, type?: IntegrationType) {
  const { organizationId } = useAppOrganization()
  return useQuery<unknown>({
    queryKey: integrationToolKey(organizationId, name ?? ''),
    queryFn: () => fetchIntegrationToolDetail(name as string, type, organizationId),
    enabled: !!name && !!organizationId,
    staleTime: 30 * 1000,
    gcTime: 10 * 60 * 1000,
    refetchOnMount: true,
    refetchOnWindowFocus: true,
    refetchOnReconnect: true,
  })
}

/**
 * Invalidate the integrations browse list + every cached integration-tool detail.
 * Call after a write that can change connection state (e.g. a credential change) so
 * the browse grid / tool detail reflect it (the F2 fix).
 */
export function invalidateIntegrations(): void {
  const qc = getQueryClient()
  void qc.invalidateQueries({ queryKey: integrationsKeys.all })
  void qc.invalidateQueries({ queryKey: [INTEGRATION_TOOL_KEY] })
}

/** Imperatively warm the integrations browse list (background prefetch). */
export function prefetchIntegrations(): void {
  const orgId = getSelectedOrganizationId()
  if (!orgId) return
  void getQueryClient().prefetchQuery({
    queryKey: integrationsKeys.list(orgId),
    queryFn: () => fetchIntegrations(orgId),
    staleTime: 60 * 60 * 1000,
  })
}

/** Hook form of invalidateIntegrations. */
export function useInvalidateIntegrations() {
  const queryClient = useQueryClient()
  return () => {
    void queryClient.invalidateQueries({ queryKey: integrationsKeys.all })
    void queryClient.invalidateQueries({ queryKey: [INTEGRATION_TOOL_KEY] })
  }
}
