// Modified for the self-hosted version of ModuleX.
'use client'

import { useQuery } from '@tanstack/react-query'
import { workflowsAPI } from '@/lib/api/workflows'
import { useAppOrganization } from '@/hooks/use-app-organization'
import { workflowsListKeys } from '@/hooks/use-workflows-list-seed'
import type { WorkflowListItem } from '@/lib/websocket/types'

interface WorkflowsListResponse {
  workflows: (Omit<WorkflowListItem, 'live_deployment_id'> &
    Pick<Partial<WorkflowListItem>, 'live_deployment_id'>)[]
  total: number
}

/**
 * The org's workflows, for the endpoint dialog's workflow picker. Deliberately
 * on the SAME query key as the canvas list seed so the two share one cache entry
 * — opening the picker after visiting the canvas costs nothing.
 */
export function useOrgWorkflows(enabled = true) {
  const { organizationId } = useAppOrganization()
  return useQuery<WorkflowsListResponse>({
    queryKey: workflowsListKeys.list(organizationId),
    queryFn: async () => {
      const response = await fetch('/api/workflows/list')
      if (!response.ok) throw new Error(`Failed to load workflows (${response.status})`)
      return response.json()
    },
    enabled: enabled && !!organizationId,
    staleTime: 60 * 1000,
  })
}

export const workflowDeploymentsKeys = {
  all: ['workflow-deployments'] as const,
  list: (orgId: string | null, workflowId: string) =>
    [...workflowDeploymentsKeys.all, orgId, workflowId] as const,
}

const DEPLOYMENTS_PAGE_SIZE = 50

export function useWorkflowDeployments(workflowId: string | null, enabled = true) {
  const { organizationId } = useAppOrganization()
  return useQuery({
    queryKey: workflowDeploymentsKeys.list(organizationId, workflowId ?? ''),
    queryFn: () =>
      workflowsAPI.listDeployments(workflowId as string, { limit: DEPLOYMENTS_PAGE_SIZE }),
    enabled: enabled && !!organizationId && !!workflowId,
    staleTime: 60 * 1000,
  })
}
