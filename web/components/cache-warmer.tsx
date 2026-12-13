// Modified for the self-hosted version of ModuleX.
'use client'

import { useEffect } from 'react'
import { useUser } from '@/lib/auth/local-user'
import { useAppOrganization } from '@/hooks/use-app-organization'
import { prefetchModels } from '@/hooks/use-models'
import { prefetchOrgSettings } from '@/hooks/use-org-settings'
import { prefetchCredentials } from '@/hooks/use-credentials'
import { prefetchIntegrations } from '@/hooks/use-integrations'
import { prefetchBuilderDetails } from '@/hooks/use-builder-details'
import { prefetchFileFolders, prefetchFilesIndex } from '@/hooks/use-files'
import { prefetchKnowledgeBases } from '@/hooks/use-knowledge-bases'
import { prefetchAssistantChats } from '@/hooks/use-assistant-chats'
import { prefetchWorkflowsList } from '@/hooks/use-workflows-list-seed'

// High-traffic, route-independent, org-scoped queries worth warming so the FIRST
// visit to each surface is instant — not just warm revisits. Each helper reuses its
// hook's exact key factory + queryFn and respects its staleTime, so a warmed entry
// counts as fresh and the consuming mount won't immediately refetch. Ordered by
// reach for model pickers, workspace settings, credentials and the file tree.
// The knowledge base list
// kills the Knowledge first-paint skeleton. Route-param queries (per-tool detail)
// and rare/heavy endpoints (api-keys, logs) stay excluded — warming them would
// tax the landing route for surfaces few sessions visit (the settings dialog
// runs its own open-wave instead).
const WARMERS: ReadonlyArray<() => void> = [
  prefetchModels,
  prefetchOrgSettings,
  prefetchCredentials,
  prefetchIntegrations,
  prefetchBuilderDetails,
  prefetchFileFolders,
  prefetchFilesIndex,
  prefetchKnowledgeBases,
  prefetchWorkflowsList,
]

// Fire in small waves across idle ticks so warming never bursts as one request
// storm competing with the landing route's own critical data.
const WARM_BATCH = 2

function scheduleIdle(cb: () => void): () => void {
  if (typeof requestIdleCallback !== 'undefined') {
    const id = requestIdleCallback(cb, { timeout: 10000 })
    return () => cancelIdleCallback(id)
  }
  const id = setTimeout(cb, 3000)
  return () => clearTimeout(id)
}

/**
 * Background cache warmer. On app entry (once auth + org resolve) and on every org
 * switch, idle-prefetches the focused org's high-traffic queries so first
 * navigations feel instant — not just warm revisits.
 *
 * Keys off the RESOLVED orgId from useAppOrganization rather than the
 * `organization-changed` event, which buys the required purge-before-prefetch
 * ordering for free: that event's synchronous listeners (including
 * purgeOrgScopedQueries in the QueryProvider) all run before React flushes
 * useAppOrganization's state update, so this effect re-runs — and only then defers to
 * idle — strictly after the old org has been evicted. No race, nothing to sequence by
 * hand. Warming is best-effort: prefetchQuery never throws, and each call is guarded,
 * so a failed warm is silent and never blocks the page the user landed on.
 */
export function CacheWarmer() {
  const { organizationId } = useAppOrganization()
  // Chat list is user-scoped as well as org-scoped, so its warm needs the
  // resolved Clerk user — it can't live in the id-free WARMERS list.
  const { user } = useUser()
  const userId = user?.id ?? null

  useEffect(() => {
    if (!organizationId) return

    const cancels: Array<() => void> = []
    let queue = [...WARMERS]
    if (userId) {
      const orgId = organizationId
      queue = [...queue, () => prefetchAssistantChats(orgId, userId)]
    }

    const pump = () => {
      const batch = queue.slice(0, WARM_BATCH)
      queue = queue.slice(WARM_BATCH)
      for (const warm of batch) {
        try {
          warm()
        } catch {
          // Best-effort; a failed prefetch must never surface or block.
        }
      }
      if (queue.length) cancels.push(scheduleIdle(pump))
    }

    cancels.push(scheduleIdle(pump))

    // An org switch (or unmount) mid-warm cancels the pending schedule, so we never
    // keep warming the previous org after its purge.
    return () => {
      for (const cancel of cancels) cancel()
    }
  }, [organizationId, userId])

  return null
}
