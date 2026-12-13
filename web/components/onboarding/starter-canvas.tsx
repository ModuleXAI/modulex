// Modified for the self-hosted version of ModuleX.
'use client'

import { cn } from '@/lib/utils'

export function StarterCanvas({ className }: { className?: string }) {

  return (
    <svg
      className={cn('h-full w-full', className)}
      viewBox="0 0 300 460"
      preserveAspectRatio="xMidYMid slice"
      fill="none"
      aria-hidden="true"
    >
      <defs>
        <pattern
          id="onb-starter-dots"
          width="17"
          height="17"
          patternUnits="userSpaceOnUse"
        >
          <circle cx="1" cy="1" r="1" fill="currentColor" />
        </pattern>
      </defs>

      <rect
        width="300"
        height="460"
        fill="url(#onb-starter-dots)"
        className="text-foreground"
        opacity="0.07"
      />
      <rect width="300" height="460" fill="url(#onb-starter-skylight)" />


    </svg>
  )
}
