'use client'

import { useEffect } from 'react'
import { useQuery } from '@tanstack/react-query'
import { canSee, loadStoredOrganization } from '@/components/shell/rail-config'
import { useAppOrganization } from '@/hooks/use-app-organization'
import { getQueryClient } from '@/lib/query-client'
import { getSelectedOrganizationId } from '@/lib/utils/organization'
import { useWorkflowSyncStore } from '@/stores/workflow-sync-store'
import type { WorkflowListItem } from '@/lib/websocket/types'

export const workflowsListKeys = {
  all: ['workflows-list'] as const,
  list: (orgId: string | null) => ['workflows-list', orgId] as const,
}

interface WorkflowsListResponse {
  // REST items omit live_deployment_id (the canvas reads it from the socket's
  // joined event, never from the list) — otherwise the WorkflowListItem shape.
  workflows: (Omit<WorkflowListItem, 'live_deployment_id'> &
    Pick<Partial<WorkflowListItem>, 'live_deployment_id'>)[]
  total: number
}

async function fetchWorkflowsList(): Promise<WorkflowsListResponse> {
  const res = await fetch('/api/workflows/list')
  if (!res.ok) throw new Error(`Failed (${res.status})`)
  return res.json()
}

// The REST list endpoint is admin/owner-gated server-side; members keep the
// socket-only path (today's behavior) instead of a guaranteed 403 per warm.
function canSeedList(): boolean {
  const org = loadStoredOrganization()
  return Boolean(org?.id && canSee('adminOrOwner', org.role, Boolean(org.slug)))
}

/**
 * Provisional canvas-list fill: the workflow list is socket-owned Zustand, so
 * entering /canvas cold shows a full-screen pulse until the socket round-trip
 * returns WORKFLOWS_LIST. This seeds the store from the REST snapshot (warmed
 * by the CacheWarmer) the moment the canvas section mounts — the socket's
 * authoritative overwrite lands unchanged on top. Applies only while the
 * store hasn't loaded, so it can never clobber live socket state.
 */
export function useWorkflowListSeed(): void {
  const { organizationId } = useAppOrganization()

  const query = useQuery<WorkflowsListResponse>({
    queryKey: workflowsListKeys.list(organizationId),
    queryFn: fetchWorkflowsList,
    enabled: Boolean(organizationId) && canSeedList(),
    staleTime: 60 * 1000,
    refetchOnMount: true,
  })

  const workflowListLoaded = useWorkflowSyncStore(state => state.workflowListLoaded)
  const data = query.data
  useEffect(() => {
    if (!data || workflowListLoaded) return
    useWorkflowSyncStore
      .getState()
      .seedWorkflowList(data.workflows as WorkflowListItem[], data.total)
  }, [data, workflowListLoaded])
}

export function prefetchWorkflowsList(): void {
  const orgId = getSelectedOrganizationId()
  if (!orgId || !canSeedList()) return
  void getQueryClient().prefetchQuery({
    queryKey: workflowsListKeys.list(orgId),
    queryFn: fetchWorkflowsList,
    staleTime: 60 * 1000,
  })
}
