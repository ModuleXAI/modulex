'use client'

import { useRef } from 'react'
import { cn } from '@/lib/utils'

export interface OptionCardGroupProps<T extends string> {
  ariaLabel: string
  options: { value: T; render: React.ReactNode }[]
  /** Fires on click (Enter/Space are native button activation). */
  onSelect: (value: T) => void
  columns?: 1 | 2
}

/**
 * One-of-N chooser where choosing acts immediately (advances the flow), so the
 * options are plain buttons in a labeled group — not radios with a persistent
 * checked state. Roving tabindex: the group is one Tab stop; arrows move
 * within it (wrapping); Enter/Space activate the focused card natively.
 * Focus-visible mirrors hover per the interactive-surface contract (the global
 * kill block removes rings — each card carries its own tier shift).
 */
export function OptionCardGroup<T extends string>({
  ariaLabel,
  options,
  onSelect,
  columns = 1,
}: OptionCardGroupProps<T>) {
  const itemsRef = useRef<(HTMLButtonElement | null)[]>([])
  const focusedIndexRef = useRef(0)

  const focusItem = (index: number) => {
    const count = options.length
    const next = (index + count) % count
    focusedIndexRef.current = next
    itemsRef.current[next]?.focus()
  }

  const onKeyDown = (event: React.KeyboardEvent) => {
    const current = focusedIndexRef.current
    switch (event.key) {
      case 'ArrowDown':
      case 'ArrowRight':
        event.preventDefault()
        focusItem(current + 1)
        break
      case 'ArrowUp':
      case 'ArrowLeft':
        event.preventDefault()
        focusItem(current - 1)
        break
      case 'Home':
        event.preventDefault()
        focusItem(0)
        break
      case 'End':
        event.preventDefault()
        focusItem(options.length - 1)
        break
    }
  }

  return (
    <div
      role="group"
      aria-label={ariaLabel}
      onKeyDown={onKeyDown}
      className={cn(
        'grid gap-2',
        columns === 2 ? 'grid-cols-1 sm:grid-cols-2' : 'grid-cols-1'
      )}
    >
      {options.map((option, index) => (
        <button
          key={option.value}
          ref={(el) => {
            itemsRef.current[index] = el
          }}
          type="button"
          tabIndex={index === focusedIndexRef.current ? 0 : -1}
          onFocus={() => {
            focusedIndexRef.current = index
          }}
          onClick={() => onSelect(option.value)}
          className={cn(
            'group/card flex items-center gap-3 rounded-md border px-3.5 py-3 text-left',
            'cursor-pointer transition duration-fast ease-motion-out',
            // The panel sits at the app tier (--bg-app), so each card steps one
            // tier up to --bg-surface to read as a distinct surface in BOTH
            // themes: dark #1b1b1b pops on #121212; light #fafafa on #ffffff is
            // a gentle step, so a whisper-soft drop shadow carries the edge on
            // light (dark needs none — the tier already separates it).
            'border-fill-2 bg-card',
            'shadow-[0_1px_2px_rgba(0,0,0,0.04)] dark:shadow-none',
            'hover:bg-fill-2 hover:border-border',
            'focus-visible:bg-fill-2 focus-visible:border-border focus-visible:shadow-focus'
          )}
        >
          {option.render}
        </button>
      ))}
    </div>
  )
}
