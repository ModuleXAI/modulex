'use client'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger
} from '@/components/ui/tooltip'
import { SidebarLeftIcon } from '@/components/shell/icons/sidebar-left'
import { useShellStore } from '@/stores/shell-store'
import { cn } from '@/lib/utils'
import React from 'react'

export interface HeadBarProps {
  label?: React.ReactNode
  left?: React.ReactNode
  right?: React.ReactNode
  actions?: React.ReactNode
  /** Desktop second-panel toggle (leftmost element). Pass false on panel-less sections. */
  showPanelButton?: boolean
  className?: string
}

/**
 * The universal content-screen header (reference HeadBar): min-h 48px, 12px
 * padding, 4px group gaps, 14px medium label — NO background, NO bottom rule;
 * separation comes from the layered surfaces. The mobile button (<640px)
 * toggles the nav rail; the desktop button toggles the 240px second panel
 * (also on ⌘B, registered by AppShell).
 */
export function HeadBar({
  label,
  left,
  right,
  actions,
  showPanelButton = true,
  className
}: HeadBarProps) {
  const showPanel = useShellStore(state => state.showPanel)
  const togglePanel = useShellStore(state => state.togglePanel)
  const toggleRail = useShellStore(state => state.toggleRail)

  return (
    <div className={cn('flex min-h-12 shrink-0 justify-between border-b border-fill-3 p-3', className)}>
      <div className="flex min-w-0 items-center gap-x-1">
        <Button
          variant="ghost"
          size="sm"
          className="sm:hidden"
          aria-label="Toggle navigation"
          onClick={toggleRail}
        >
          <SidebarLeftIcon size={16} />
        </Button>

        {showPanelButton && (
          <Tooltip>
              <TooltipTrigger asChild>
                <Button
                  variant="ghost"
                  size="sm"
                  className="hidden sm:inline-flex"
                  aria-label={showPanel ? 'Hide sidebar' : 'Show sidebar'}
                  onClick={togglePanel}
                >
                  <SidebarLeftIcon size={16} />
                </Button>
              </TooltipTrigger>
              <TooltipContent side="bottom" className="flex items-center gap-x-1">
                {showPanel ? 'Hide' : 'Show'} sidebar
                <Badge variant="kbd">⌘B</Badge>
              </TooltipContent>
          </Tooltip>
        )}

        {left}

        {label && (
          <span className="truncate px-1 text-sm font-medium text-(--text-primary)">{label}</span>
        )}

        {actions}
      </div>

      <div className="flex items-center gap-x-1">{right}</div>
    </div>
  )
}
