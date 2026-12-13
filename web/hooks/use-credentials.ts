// Modified for the self-hosted version of ModuleX.
'use client'

import { isPublicTool } from '@/lib/public-tools'
import { useCallback } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { credentialsAPI } from '@/lib/api/credentials'
import { getQueryClient } from '@/lib/query-client'
import { useAppOrganization } from '@/hooks/use-app-organization'
import { getSelectedOrganizationId } from '@/lib/utils/organization'
import { modelsKeys } from '@/hooks/use-models'
import { invalidateIntegrations } from '@/hooks/use-integrations'
import {
  isGroupedResponse,
  type Credential,
  type CredentialsResponse,
  type GroupedResponse,
} from '@/types/credentials'

export const credentialsKeys = {
  all: ['credentials'] as const,
  list: (orgId: string | null) => [...credentialsKeys.all, orgId] as const,
}

const credentialsQueryFn = () => credentialsAPI.list()
const EMPTY_CREDS: Credential[] = []

function asGrouped(data: CredentialsResponse | undefined): GroupedResponse | null {
  return data && isGroupedResponse(data) ? data : null
}

// Pure derivations of the grouped credentials snapshot, shared by the hook and by
// the builder's imperative call sites. Safe defaults when the snapshot is absent.
export function credentialsForIntegration(
  grouped: GroupedResponse | null,
  integrationName: string
): Credential[] {
  return grouped?.integrations?.[integrationName]?.credentials ?? EMPTY_CREDS
}
export function defaultCredentialForIntegration(
  grouped: GroupedResponse | null,
  integrationName: string
): Credential | null {
  return credentialsForIntegration(grouped, integrationName).find((c) => c.is_default) ?? null
}
export function hasCredentialForIntegration(
  grouped: GroupedResponse | null,
  integrationName: string
): boolean {
  return isPublicTool(integrationName) || credentialsForIntegration(grouped, integrationName).length > 0
}

/**
 * Org-scoped credentials list, owned by React Query — the single authority shared by
 * the credentials settings page and the builder (node palette, inspector, validation).
 * SWR posture — short staleTime plus revalidate on mount/focus/reconnect — so a revisit
 * paints the cached snapshot instantly while a credential change anywhere refreshes
 * everyone. Reactive org id (useAppOrganization) so the query re-keys and refetches on
 * org switch, including the non-slug /settings route that doesn't remount on switch.
 */
export function useCredentials() {
  const { organizationId, isLoading: isOrgLoading } = useAppOrganization()
  const query = useQuery<CredentialsResponse>({
    queryKey: credentialsKeys.list(organizationId),
    queryFn: credentialsQueryFn,
    enabled: !!organizationId,
    staleTime: 30 * 1000,
    gcTime: 10 * 60 * 1000,
    refetchOnMount: true,
    refetchOnWindowFocus: true,
    refetchOnReconnect: true,
  })

  const credentials = asGrouped(query.data)
  const getCredentialsForIntegration = useCallback(
    (name: string) => credentialsForIntegration(credentials, name),
    [credentials]
  )
  const getDefaultCredential = useCallback(
    (name: string) => defaultCredentialForIntegration(credentials, name),
    [credentials]
  )
  const checkHasCredential = useCallback(
    (name: string) => hasCredentialForIntegration(credentials, name),
    [credentials]
  )

  return {
    ...query,
    // Count org resolution as loading so a cold mount shows the skeleton rather
    // than a one-frame empty-state flash before the org id is read from storage.
    isLoading: query.isLoading || isOrgLoading,
    credentials,
    getCredentialsForIntegration,
    getDefaultCredential,
    hasCredentialForIntegration: checkHasCredential,
  }
}

// ---- Imperative, non-hook accessors (for write handlers and the OAuth flow that
// read/refresh credentials outside React render). They use the browser-singleton
// query client, mirroring the assistant store's getQueryClient() pattern.

/** Read the cached credentials snapshot for the current org (no fetch). */
export function readCredentials(): GroupedResponse | null {
  const orgId = getSelectedOrganizationId()
  return asGrouped(getQueryClient().getQueryData<CredentialsResponse>(credentialsKeys.list(orgId)))
}

/**
 * Imperatively warm the credentials list (background prefetch). Reuses this hook's
 * key + queryFn at the same staleTime so a warmed entry counts as fresh — the
 * builder's pickers/validation read it without an immediate refetch.
 */
export function prefetchCredentials(): void {
  const orgId = getSelectedOrganizationId()
  if (!orgId) return
  void getQueryClient().prefetchQuery({
    queryKey: credentialsKeys.list(orgId),
    queryFn: credentialsQueryFn,
    staleTime: 30 * 1000,
  })
}

/**
 * Invalidate the credentials list (refetches mounted observers, marks the rest stale
 * for their next mount) AND the credential-scoped model catalog. The model fan-out is
 * the F1 fix, preserved here from the retired Zustand store.
 */
export function invalidateCredentials(): void {
  const qc = getQueryClient()
  void qc.invalidateQueries({ queryKey: credentialsKeys.all })
  void qc.invalidateQueries({ queryKey: modelsKeys.all, refetchType: 'all' })
  // F2: a credential change can flip an integration's connection state.
  invalidateIntegrations()
}

/**
 * Force a fresh credentials fetch and return the new snapshot — for flows that must
 * read credentials immediately after a write (e.g. the OAuth popup-close fallback that
 * diffs the list to detect the newly created credential). Also refreshes the catalog.
 */
export async function refetchCredentials(): Promise<GroupedResponse | null> {
  const orgId = getSelectedOrganizationId()
  if (!orgId) return null
  const qc = getQueryClient()
  const data = await qc.fetchQuery<CredentialsResponse>({
    queryKey: credentialsKeys.list(orgId),
    queryFn: credentialsQueryFn,
    staleTime: 0,
  })
  void qc.invalidateQueries({ queryKey: modelsKeys.all, refetchType: 'all' })
  invalidateIntegrations()
  return asGrouped(data)
}

/** Hook form of invalidateCredentials for components that prefer a hook. */
export function useInvalidateCredentials() {
  const queryClient = useQueryClient()
  return () => queryClient.invalidateQueries({ queryKey: credentialsKeys.all })
}
