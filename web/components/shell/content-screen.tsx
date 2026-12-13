import { cn } from '@/lib/utils'
import React from 'react'

/**
 * The universal content screen — tier 3 of the three-layer shell: 6px radius,
 * shadow-xs, fill-3 hairline. `min-w-[calc(100vw-24px)]` is the mobile
 * degradation trick: below 640px the screen refuses to shrink under the full
 * remaining viewport (24px = app pad ×2 + rail gap + wrapper pad ×2 + section
 * gap), so an open panel is pushed off-canvas instead of squeezing content.
 * Every page renders inside one of these; no page gets a bespoke shell.
 */
export function ContentScreen({
  className,
  children,
  ...props
}: React.HTMLAttributes<HTMLDivElement>) {
  return (
    <div
      className={cn(
        'relative flex w-full min-w-[calc(100vw-24px)] flex-col overflow-hidden rounded-sm bg-(--bg-elevated) shadow-xs before:inside-border before:border-fill-3 sm:min-w-[unset]',
        className
      )}
      {...props}
    >
      {children}
    </div>
  )
}
