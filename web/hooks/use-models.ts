// Modified for the self-hosted version of ModuleX.
'use client'

import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useCallback, useMemo } from 'react'
import { getQueryClient } from '@/lib/query-client'
import { useAppOrganization } from '@/hooks/use-app-organization'
import { getSelectedOrganizationId } from '@/lib/utils/organization'
import type { Model } from '@/lib/types/models'

interface UseModelsResult {
  models: Model[]
  activeModels: Model[]
  inactiveModels: Model[]
  embeddingModels: Model[]
  chatModels: Model[]
  loading: boolean
  error: string | null
  refetch: () => Promise<void>
}

interface ModelsData {
  models: Model[]
  activeModels: Model[]
  inactiveModels: Model[]
}

export const modelsKeys = {
  all: ['models'] as const,
  list: (orgId: string | null) => [...modelsKeys.all, orgId] as const,
}

const EMPTY_MODELS: Model[] = []

async function fetchModels(orgId: string | null): Promise<ModelsData> {
  if (!orgId) throw new Error('Select a workspace first')
  // no-store so the browser HTTP cache can't replay a stale catalog after a
  // credential change; React Query is the single freshness authority here.
  const response = await fetch('/api/models', {
    headers: { 'X-Organization-ID': orgId }, cache: 'no-store',
  })
  const data = await response.json()

  if (!data.success) {
    throw new Error(data.error || 'Failed to fetch models')
  }

  return {
    models: data.models || [],
    activeModels: data.active || [],
    inactiveModels: data.inactive || [],
  }
}

/**
 * Imperatively warm the model catalog (background prefetch). Reuses this hook's key
 * + queryFn at the same staleTime so a warmed entry counts as fresh — the next
 * picker mount paints it without an immediate refetch.
 */
export function prefetchModels(): void {
  const orgId = getSelectedOrganizationId()
  if (!orgId) return
  void getQueryClient().prefetchQuery({
    queryKey: modelsKeys.list(orgId),
    queryFn: () => fetchModels(orgId),
    staleTime: 30 * 1000,
  })
}

/**
 * Organization-scoped model catalog (credential-scoped on the backend). SWR posture
 * — short staleTime plus revalidate on mount/focus/reconnect — so a credential or
 * visibility change is reflected promptly and never shown blindly stale. The
 * credentials store also invalidates this key on every credential write; this
 * posture is the backstop for any indirect change that didn't fan out. Org-scoped
 * key so switching orgs refetches.
 */
export function useModels(): UseModelsResult {
  const { organizationId: orgId } = useAppOrganization()
  const queryClient = useQueryClient()

  const query = useQuery<ModelsData>({
    enabled: !!orgId,
    queryKey: modelsKeys.list(orgId),
    queryFn: () => fetchModels(orgId),
    staleTime: 30 * 1000,
    // Long gcTime so the persisted snapshot (see QueryProvider) survives for
    // cold paint; the 30s staleTime still revalidates right after restore.
    gcTime: 24 * 60 * 60 * 1000,
    // SWR backstop (opt-in per key; the global hold-posture default is untouched):
    // a missed or indirect invalidation self-heals on the next picker mount, tab
    // focus, or reconnect.
    refetchOnMount: true,
    refetchOnWindowFocus: true,
    refetchOnReconnect: true,
  })

  const models = query.data?.models ?? EMPTY_MODELS
  const activeModels = query.data?.activeModels ?? EMPTY_MODELS
  const inactiveModels = query.data?.inactiveModels ?? EMPTY_MODELS

  const refetch = useCallback(async () => {
    await queryClient.invalidateQueries({ queryKey: modelsKeys.list(orgId) })
  }, [queryClient, orgId])

  // Filter embedding models (is_embedding: true)
  const embeddingModels = useMemo(() => {
    return models.filter(model => model.is_embedding === true)
  }, [models])

  // Filter chat models (is_embedding: false or undefined)
  const chatModels = useMemo(() => {
    return models.filter(model => !model.is_embedding)
  }, [models])

  return {
    models,
    activeModels,
    inactiveModels,
    embeddingModels,
    chatModels,
    loading: query.isLoading,
    error: query.error ? (query.error as Error).message : null,
    refetch,
  }
}

// Get embedding models grouped by integration
export interface EmbeddingModelGroup {
  integrationName: string
  integrationDisplayName: string
  models: Model[]
}

export function useEmbeddingModels() {
  const { embeddingModels, loading, error, refetch } = useModels()

  // Group embedding models by integration
  const groupedModels = useMemo(() => {
    const groups: Record<string, EmbeddingModelGroup> = {}

    embeddingModels.forEach(model => {
      const key = model.integration_name
      if (!groups[key]) {
        groups[key] = {
          integrationName: model.integration_name,
          integrationDisplayName: model.integration_display_name,
          models: [],
        }
      }
      groups[key].models.push(model)
    })

    return Object.values(groups)
  }, [embeddingModels])

  return {
    embeddingModels,
    groupedModels,
    hasEmbeddingModels: embeddingModels.length > 0,
    loading,
    error,
    refetch,
  }
}
