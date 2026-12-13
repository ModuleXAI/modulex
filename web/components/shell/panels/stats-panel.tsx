'use client'

import { canSee, loadStoredOrganization } from '@/components/shell/rail-config'
import { Panel, PanelRow } from '@/components/shell/section-shell'
import { ROUTES } from '@/lib/routes'
import { usePathname, useRouter, useSearchParams } from 'next/navigation'
import React from 'react'

const ANALYTICS_ROWS = [
  { tab: 'overview', label: 'Overview' },
  { tab: 'tools', label: 'Tools' },
  { tab: 'llm-usage', label: 'LLM Usage' }
] as const

/**
 * Stats section panel (approved addendum): the former in-page analytics tabs
 * as rows (?tab= on /analytics) plus Logs (ownerOnly) as the fourth row
 * routing to /logs — Logs' approved home now that there is no shared
 * settings panel.
 */
export function StatsPanel() {
  const router = useRouter()
  const pathname = usePathname() ?? ''
  const searchParams = useSearchParams()

  const onLogs = pathname.startsWith(ROUTES.LOGS)
  const activeTab = onLogs ? null : searchParams.get('tab') || 'overview'

  const [org, setOrg] = React.useState<{ role?: string | null; slug?: string } | null>(null)
  React.useEffect(() => {
    setOrg(loadStoredOrganization())
    const handler = () => setOrg(loadStoredOrganization())
    const clearHandler = () => setOrg(null)
    window.addEventListener('organization-changed', handler)
    window.addEventListener('organization-cleared', clearHandler)
    return () => {
      window.removeEventListener('organization-changed', handler)
      window.removeEventListener('organization-cleared', clearHandler)
    }
  }, [])
  const showLogs = canSee('ownerOnly', org?.role, Boolean(org?.slug))

  const Row = ({
    label,
    selected,
    onClick
  }: {
    label: string
    selected: boolean
    onClick: () => void
  }) => (
    <PanelRow selected={selected} onClick={onClick}>
      <span className="min-w-0 flex-1 truncate">{label}</span>
    </PanelRow>
  )

  return (
    <Panel title="Stats">
      <nav
        aria-label="Analytics views"
        className="min-h-0 grow overflow-y-auto no-scrollbar p-2 pt-0"
      >
        <div className="flex flex-col gap-0.5">
          {ANALYTICS_ROWS.map(row => (
            <Row
              key={row.tab}
              label={row.label}
              selected={activeTab === row.tab}
              onClick={() => router.replace(`${ROUTES.ANALYTICS}?tab=${row.tab}`, { scroll: false })}
            />
          ))}
          {showLogs && (
            <Row
              label="Logs"
              selected={onLogs}
              onClick={() => router.push(ROUTES.LOGS)}
            />
          )}
        </div>
      </nav>
    </Panel>
  )
}
