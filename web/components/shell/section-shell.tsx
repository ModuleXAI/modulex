'use client'

import { InputGroup, InputGroupAddon, InputGroupInput } from '@/components/ui/input-group'
import { useMinSm } from '@/hooks/use-min-sm'
import { useShellStore } from '@/stores/shell-store'
import { cn } from '@/lib/utils'
import { Search } from 'lucide-react'
import { AnimatePresence, motion } from 'motion/react'
import React from 'react'

/**
 * Section layout — the per-area row inside the tier-2 wrapper (reference
 * ChatsLayout): 4px gap, optional 240px second panel, content screen(s).
 * Panel visibility: >=640px follows showPanel; <640px it follows the rail
 * state (panel and rail travel together on mobile, as in the reference).
 * The panel animates width 240↔0 + opacity over 200ms, with no mount
 * animation on first render.
 */
export function SectionShell({
  panel,
  children
}: {
  panel?: React.ReactNode
  children: React.ReactNode
}) {
  const isMinSm = useMinSm()
  const showPanel = useShellStore(state => state.showPanel)
  const showRail = useShellStore(state => state.showRail)
  const open = Boolean(panel) && (isMinSm ? showPanel : showRail)

  return (
    <div className="flex h-full w-full gap-x-1">
      {panel && (
        // initial={false} on AnimatePresence = no mount animation on first
        // render; later opens/closes animate (reference isInitialRender flag)
        <AnimatePresence initial={false}>
          {open && (
            <motion.div
              initial={{ width: 0, opacity: 0 }}
              animate={{ width: 240, opacity: 1 }}
              exit={{ width: 0, opacity: 0 }}
              transition={{ duration: 0.2 }}
            >
              {panel}
            </motion.div>
          )}
        </AnimatePresence>
      )}
      {children}
    </div>
  )
}

/**
 * Second panel — COMPLETELY TRANSPARENT (no background, no radius): it shows
 * the tier-2 wrapper behind it; the wrapper's rounded corners are what read
 * as the panel's corners. Header row 8px pad, 16px medium title. Scroll is
 * owned by a `grow` child inside `children`, never the panel itself.
 */
export function Panel({
  title,
  action,
  className,
  children
}: {
  title: React.ReactNode
  action?: React.ReactNode
  className?: string
  children?: React.ReactNode
}) {
  return (
    <div className={cn('flex h-full w-60 flex-shrink-0 flex-col', className)}>
      <div className="flex shrink-0 items-center justify-between p-2">
        <span className="truncate px-1 text-base font-medium text-(--text-primary)">{title}</span>
        {action}
      </div>
      {children}
    </div>
  )
}

/**
 * Panel row — the reference SidebarSettings row grammar: rounded-6, 8×6 pad,
 * tier-1 text at rest (only the bg moves), hover fill-2, focus-visible/active
 * fill-1 + ring, selected pinned at fill-1.
 */
/** The row rungs as a class builder — shared by PanelRow and the list rows
 * (chats/workflows) that need non-button markup. */
export function panelRowClassName(selected?: boolean, className?: string) {
  return cn(
    'flex w-full items-center gap-x-2 rounded-sm px-2 py-1.5 text-left text-sm text-(--text-primary) transition-colors focus:outline-none focus-visible:bg-fill-1 focus-visible:shadow-focus active:bg-fill-1',
    selected ? 'bg-fill-1 hover:bg-fill-1' : 'hover:bg-fill-2',
    className
  )
}

export function PanelRow({
  selected,
  className,
  children,
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & { selected?: boolean }) {
  return (
    <button
      type="button"
      data-selected={selected || undefined}
      aria-current={selected ? 'true' : undefined}
      className={panelRowClassName(selected, className)}
      {...props}
    >
      {children}
    </button>
  )
}

/** Panel search — the reference chats-panel search block: p-8 on all sides,
 * giving the reference's exact 16px header-row → search gap (header pb-8 +
 * search pt-8). */
export function PanelSearch({
  value,
  onChange,
  placeholder = 'Search'
}: {
  value: string
  onChange: (value: string) => void
  placeholder?: string
}) {
  return (
    <div className="shrink-0 p-2">
      <InputGroup>
        <InputGroupAddon>
          <Search size={14} strokeWidth={1.5} aria-hidden />
        </InputGroupAddon>
        <InputGroupInput
          type="search"
          value={value}
          placeholder={placeholder}
          aria-label={placeholder}
          autoComplete="off"
          spellCheck={false}
          onChange={e => onChange(e.target.value)}
        />
      </InputGroup>
    </div>
  )
}
