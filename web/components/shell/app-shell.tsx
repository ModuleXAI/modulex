'use client'

import { NavRail } from '@/components/shell/nav-rail'
import { SettingsDialog } from '@/components/settings/settings-dialog'
import { TooltipProvider } from '@/components/ui/tooltip'
import { useShellStore } from '@/stores/shell-store'
import React from 'react'

/**
 * The three-layer app shell (reference MainLayout). Only THREE surfaces are
 * painted in the whole shell:
 *   1. <body> — tier 1 (bg-background) — the rail is transparent on it
 *   2. this wrapper — tier 2, rounded-8, overflow-hidden (its clipped corners
 *      are what read as the second panel's rounding)
 *   3. each ContentScreen — tier 3, rounded-6
 * 4px app margin, 4px gaps, shadow-xs + fill-3 hairline per painted layer.
 * ⌘B toggles the 240px second panel (desktop).
 */
export function AppShell({
  isAuthenticated,
  children
}: {
  isAuthenticated: boolean
  children: React.ReactNode
}) {
  const togglePanel = useShellStore(state => state.togglePanel)

  React.useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === 'b') {
        event.preventDefault()
        togglePanel()
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [togglePanel])

  return (
    // App-level TooltipProvider: the retired SidebarProvider used to carry
    // this (delayDuration 0); every Tooltip in the tree depends on it.
    <TooltipProvider delayDuration={0}>
      <div className="app-shell flex h-dvh gap-x-1 p-1">
        {isAuthenticated && <NavRail />}

        <div className="app-shell-wrapper relative w-full overflow-hidden rounded-md bg-(--bg-surface) p-1 shadow-xs before:inside-border before:border-fill-3">
          {children}
        </div>
      </div>
      {isAuthenticated ? <SettingsDialog /> : null}
    </TooltipProvider>
  )
}
