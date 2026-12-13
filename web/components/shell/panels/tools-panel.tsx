'use client'

import { Panel, PanelRow } from '@/components/shell/section-shell'
import { useIntegrations } from '@/hooks/use-integrations'
import { ROUTES } from '@/lib/routes'
import { usePathname, useRouter, useSearchParams } from 'next/navigation'
import React from 'react'

type ToolLike = { categories?: string[] | null }

/**
 * Tools section panel (approved addendum): integration categories — All +
 * the same groups the browse grid renders (categories[0] || 'Other',
 * alphabetical with Other last) — driving a ?category= URL param that the
 * grid filters on. Shares the integrations React Query cache with the page.
 */
export function ToolsPanel() {
  const router = useRouter()
  // Navigate relative to the current pathname: /integrations in the app, but
  // the /dev/integrations-preview harness mounts this panel on its own URL
  // and must stay there (its fixtures are keyed to that route).
  const pathname = usePathname() ?? ROUTES.INTEGRATIONS
  const searchParams = useSearchParams()
  const active = searchParams.get('category')

  const { integrations } = useIntegrations()

  const categories = React.useMemo(() => {
    const counts = new Map<string, number>()
    for (const tool of (integrations ?? []) as ToolLike[]) {
      const category = tool.categories?.[0] || 'Other'
      counts.set(category, (counts.get(category) ?? 0) + 1)
    }
    const names = [...counts.keys()].sort((a, b) => {
      if (a === 'Other') return 1
      if (b === 'Other') return -1
      return a.localeCompare(b)
    })
    return names.map(name => ({ name, count: counts.get(name) ?? 0 }))
  }, [integrations])

  const total = React.useMemo(
    () => categories.reduce((sum, c) => sum + c.count, 0),
    [categories]
  )

  const select = (category: string | null) => {
    const params = new URLSearchParams(searchParams.toString())
    if (category) params.set('category', category)
    else params.delete('category')
    // Category selection always exits a tool detail (QA ruling): drop the
    // inline-detail param and land on the integrations ROOT even from an
    // inline ?tool= detail. It also exits the credentials view — categories
    // only filter the browse grid.
    params.delete('tool')
    params.delete('view')
    const qs = params.toString()
    router.replace(qs ? `${pathname}?${qs}` : pathname)
  }

  const Row = ({
    label,
    count,
    selected,
    onClick
  }: {
    label: string
    count: number
    selected: boolean
    onClick: () => void
  }) => (
    <PanelRow selected={selected} onClick={onClick}>
      <span className="min-w-0 flex-1 truncate">{label}</span>
      <span className="shrink-0 text-xs tabular-nums text-(--text-tier-3)">{count}</span>
    </PanelRow>
  )

  return (
    <Panel title="Tools">
      <nav
        aria-label="Integration categories"
        className="min-h-0 grow overflow-y-auto no-scrollbar p-2 pt-0"
      >
        <div className="flex flex-col gap-y-0.5">
          <Row label="All" count={total} selected={!active} onClick={() => select(null)} />
          {categories.map(category => (
            <Row
              key={category.name}
              label={category.name}
              count={category.count}
              selected={active === category.name}
              onClick={() => select(category.name)}
            />
          ))}
        </div>
      </nav>
    </Panel>
  )
}
