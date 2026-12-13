'use client'

import { cn } from '@/lib/utils'
import type { LucideIcon } from 'lucide-react'
import Link from 'next/link'
import React from 'react'

interface NavRailItemProps {
  icon: LucideIcon
  label: string
  active?: boolean
  href?: string
  onClick?: () => void
}

/**
 * Rail item — icon above label, vertical stack (reference NavigationItem,
 * translated to our scale): 20px icon in a 36×32 rounded-12 hairline chip,
 * 10px medium label. Rest = transparent chip + fill-3 hairline; hover =
 * fill-2; keyboard focus = fill-2 + ring; pressed/selected = fill-1 with a
 * fill-2 hairline. The 20px icon is a ratified shell exception to the 16px
 * icon-system anchor rule.
 */
export function NavRailItem({ icon: Icon, label, active, href, onClick }: NavRailItemProps) {
  const rootClass = cn(
    'group flex flex-col items-center gap-y-0.5 pb-0.5 focus:outline-none',
    active ? 'text-(--text-primary)' : 'text-(--text-secondary) active:text-(--text-primary)'
  )
  const chipClass = cn(
    'relative rounded-xl px-2 py-1.5 transition-colors before:inside-border group-focus-visible:shadow-focus',
    active
      ? 'bg-fill-1 before:border-fill-2'
      : 'before:border-fill-3 group-hover:bg-fill-2 group-focus-visible:bg-fill-2 group-active:bg-fill-1 group-active:before:border-fill-2'
  )

  const content = (
    <>
      <div className={chipClass}>
        <Icon size={20} strokeWidth={1.5} aria-hidden />
      </div>
      <span className="text-2xs font-medium">{label}</span>
    </>
  )

  if (href) {
    return (
      <Link
        href={href}
        onClick={onClick}
        aria-current={active ? 'page' : undefined}
        className={rootClass}
      >
        {content}
      </Link>
    )
  }

  return (
    <button
      type="button"
      onClick={onClick}
      aria-current={active ? 'page' : undefined}
      className={rootClass}
    >
      {content}
    </button>
  )
}
