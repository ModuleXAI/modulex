'use client'

import { useQuery, useQueryClient } from '@tanstack/react-query'
import { organizationsAPI } from '@/lib/api/organizations'
import { getQueryClient } from '@/lib/query-client'
import { getSelectedOrganizationId } from '@/lib/utils/organization'
import type { OrgSettings } from '@/types/organization-settings'

export const orgSettingsKeys = {
  all: ['org-settings'] as const,
  settings: (orgId: string | null) => [...orgSettingsKeys.all, orgId] as const,
}

/**
 * Imperatively warm the per-org LLM settings (background prefetch). Reuses this
 * hook's key + queryFn at the same staleTime so a warmed entry counts as fresh.
 */
export function prefetchOrgSettings(): void {
  const orgId = getSelectedOrganizationId()
  if (!orgId) return
  void getQueryClient().prefetchQuery({
    queryKey: orgSettingsKeys.settings(orgId),
    queryFn: () => organizationsAPI.getSettings(),
    staleTime: 30 * 1000,
  })
}

/**
 * Per-org LLM settings (model visibility + composer default). Shared across every
 * model picker. SWR posture — short staleTime plus revalidate on mount/focus/
 * reconnect — so a visibility change is never shown stale even if a write site
 * forgot to invalidate. Org-scoped key so switching orgs refetches.
 */
export function useOrgSettings() {
  const orgId = getSelectedOrganizationId()
  return useQuery<OrgSettings>({
    queryKey: orgSettingsKeys.settings(orgId),
    queryFn: () => organizationsAPI.getSettings(),
    enabled: !!orgId,
    staleTime: 30 * 1000,
    // Long gcTime so the persisted snapshot (see QueryProvider) survives for
    // cold paint; the 30s staleTime still revalidates right after restore.
    gcTime: 24 * 60 * 60 * 1000,
    // SWR backstop (opt-in per key; global default stays hold-posture).
    refetchOnMount: true,
    refetchOnWindowFocus: true,
    refetchOnReconnect: true,
  })
}

export function useInvalidateOrgSettings() {
  const queryClient = useQueryClient()
  return () => queryClient.invalidateQueries({ queryKey: orgSettingsKeys.all })
}
