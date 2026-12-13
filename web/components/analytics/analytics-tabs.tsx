'use client'

import { track } from '@/lib/analytics'
import {
  prefetchAnalyticsLLMUsage,
  prefetchAnalyticsOverview,
  prefetchAnalyticsTools,
} from '@/hooks/use-dashboard-query'
import { useSearchParams } from 'next/navigation'
import { useEffect } from 'react'
import { LLMUsagePanel } from './llm-usage-panel'
import { OverviewPanel } from './overview-panel'
import { ToolsPanel } from './tools-panel'

const TABS = [
  { value: 'overview', label: 'Overview', sub: 'overview' },
  { value: 'tools', label: 'Tools', sub: 'tools' },
  { value: 'llm-usage', label: 'LLM Usage', sub: 'llm_usage' },
] as const

type TabValue = (typeof TABS)[number]['value']

function isTabValue(value: string | null): value is TabValue {
  return TABS.some((t) => t.value === value)
}

/**
 * Single folded Analytics surface. Overview / Tools / LLM Usages render as
 * in-page tabs deep-linked via `?tab=`. Each panel keeps its own useQuery +
 * caching; Radix unmounts the inactive tab, so only the visible panel fetches
 * (one request per view) while React Query's 2-minute cache keeps revisits warm.
 */
export function AnalyticsTabs() {
  const searchParams = useSearchParams()
  const tabParam = searchParams.get('tab')
  const activeTab: TabValue = isTabValue(tabParam) ? tabParam : 'overview'

  // Fire analytics_tab_opened whenever a tab becomes active (initial view + on change).
  useEffect(() => {
    const sub = TABS.find((t) => t.value === activeTab)?.sub
    if (sub) {
      track('analytics_tab_opened', { sub_tab: sub as 'overview' | 'tools' | 'llm_usage' })
    }
  }, [activeTab])

  // Idle-warm the sibling tabs' default-param queries once on entry, so the
  // Stats panel rows switch instantly. The active tab's prefetch is a no-op
  // (its panel just fetched under the same key/staleTime).
  useEffect(() => {
    const warm = () => {
      prefetchAnalyticsOverview()
      prefetchAnalyticsTools()
      prefetchAnalyticsLLMUsage()
    }
    if (typeof requestIdleCallback !== 'undefined') {
      const id = requestIdleCallback(warm, { timeout: 5000 })
      return () => cancelIdleCallback(id)
    }
    const id = setTimeout(warm, 1500)
    return () => clearTimeout(id)
  }, [])

  // View switching moved to the Stats section panel (shell); this surface
  // just renders the active view. Only the visible panel mounts, so the
  // one-request-per-view behavior is unchanged.
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="min-h-0 flex-1 overflow-y-auto">
        {activeTab === 'overview' && <OverviewPanel />}
        {activeTab === 'tools' && <ToolsPanel />}
        {activeTab === 'llm-usage' && <LLMUsagePanel />}
      </div>
    </div>
  )
}
