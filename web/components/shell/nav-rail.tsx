// Modified for the self-hosted version of ModuleX.
'use client'

import OrganizationSwitcher from '@/components/organization-switcher'
import { NavRailItem } from '@/components/shell/nav-rail-item'
import { RailAvatarMenu } from '@/components/shell/rail-avatar-menu'
import { RailBell } from '@/components/shell/rail-bell'
import {
  RAIL_GROUPS,
  canSee,
  isRailItemActive,
  loadStoredOrganization
} from '@/components/shell/rail-config'
import { ModulexSidebarIcon } from '@/components/ui/icons'
import { useMinSm } from '@/hooks/use-min-sm'
import { track } from '@/lib/analytics'
import { useShellStore } from '@/stores/shell-store'
import { AnimatePresence, motion } from 'motion/react'
import { usePathname } from 'next/navigation'
import React from 'react'

/**
 * The 68px left nav rail — layer 1 of the shell. COMPLETELY TRANSPARENT (it
 * shows the tier-1 app background) and PERMANENTLY FIXED on >=640px: the
 * open value is hardcoded true on desktop, exactly like the reference; only
 * mobile follows showRail (force-closed on every route change below 640px).
 */
export function NavRail() {
  const pathname = usePathname() ?? ''
  const isMinSm = useMinSm()
  const showRail = useShellStore(state => state.showRail)
  const setShowRail = useShellStore(state => state.setShowRail)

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

  // Mobile: hide the rail on every navigation (reference MainLayout behavior).
  React.useEffect(() => {
    if (!isMinSm) setShowRail(false)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isMinSm, pathname])

  const open = isMinSm ? true : showRail

  // The oauth-callback flow renders chrome-less (former ConditionalSidebar).
  if (pathname.startsWith('/oauth/callback')) return null

  const role = org?.role
  const hasSlug = Boolean(org?.slug)
  const groups = RAIL_GROUPS.map(group =>
    group.filter(item => canSee(item.visibility, role, hasSlug))
  ).filter(group => group.length > 0)

  const handleItemClick = (key: string) => {
    if (key === 'chat') {
      track('new_chat_clicked')
      try {
        window.dispatchEvent(new CustomEvent('reset-to-new-chat'))
      } catch {}
    } else if (key === 'canvas') {
      track('workflow_builder_clicked')
    }
  }

  return (
    <AnimatePresence initial={false}>
      {open && (
        <motion.div
          initial={{ width: 0, opacity: 0 }}
          animate={{ width: 68, opacity: 1 }}
          exit={{ width: 0, opacity: 0 }}
          transition={{ duration: 0.2 }}
          className="app-nav-rail"
        >
          <div className="relative flex h-full w-17 shrink-0 flex-col gap-y-3 py-1">
            <div className="grow overflow-y-auto no-scrollbar">
              <div className="flex w-full items-center justify-center p-1">
                <ModulexSidebarIcon className="size-9" aria-hidden />
              </div>

              {/* Org switcher chip — deliberately relocatable (visual-pass call).
                  pt-3 = the panel-search gap fix's +8px, keeping the chip level
                  with the panel's title row (QA 2026-07-18). */}
              <div className="flex w-full items-center justify-center pb-1 pt-3">
                <OrganizationSwitcher variant="rail" />
              </div>

              <nav aria-label="Primary" className="flex flex-col items-center gap-y-3 py-2">
                {/* divider pill above each group — the reference's h-8 w-1
                    marks (the first doubles as its top-of-items divider) */}
                {groups.map(group => (
                  <React.Fragment key={group[0].key}>
                    <div className="h-2 w-px rounded-full bg-fill-2" aria-hidden />
                    {group.map(item => (
                      <NavRailItem
                        key={item.key}
                        icon={item.icon}
                        label={item.label}
                        href={item.route}
                        active={isRailItemActive(item, pathname)}
                        onClick={() => handleItemClick(item.key)}
                      />
                    ))}
                  </React.Fragment>
                ))}
              </nav>
            </div>

            <div className="flex shrink-0 flex-col items-center gap-y-2 py-1">
              <RailBell />
              <RailAvatarMenu />
            </div>
          </div>
        </motion.div>
      )}
    </AnimatePresence>
  )
}
