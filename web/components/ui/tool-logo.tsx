// Modified for the self-hosted version of ModuleX.
'use client'

import { useResolvedTheme } from '@/components/ui/icons'
import {
  resolveIconName
} from '@/lib/icons'
import { cn } from '@/lib/utils'
import { Icon, addCollection } from '@iconify/react/offline'
import { Blocks } from 'lucide-react'
import modulex from '@/lib/icons/modulex.json'
import logos from '@/lib/icons/logos.json'
import { memo, useMemo } from 'react'

// Register synchronously so no browser request can leave the installation for an icon.
const names = new Set<string>()
for (const icons of [modulex, logos]) {
  for (const name of Object.keys(icons.icons)) names.add(`${icons.prefix}:${name}`)
  if ('aliases' in icons) {
    for (const name of Object.keys(icons.aliases)) names.add(`${icons.prefix}:${name}`)
  }
  addCollection(icons as Parameters<typeof addCollection>[0])
}

type ToolLogoSize = 'xs' | 'sm' | 'md' | 'lg' | 'xl' | '2xl' | '3xl'

const sizeClasses: Record<ToolLogoSize, string> = {
  xs: 'w-3 h-3',
  sm: 'w-3.5 h-3.5',
  md: 'w-4 h-4',
  lg: 'w-6 h-6',
  xl: 'w-9 h-9',
  '2xl': 'w-11 h-11',
  '3xl': 'w-[52px] h-[52px]'
}

export const MAX_LOGO_SIZE = 64

interface ToolLogoProps {
  /** Tool name used as alt/aria-label fallback. */
  toolName: string
  /** Iconify icon name from backend (e.g. 'logos:slack-icon'). Anything else (URL, null) falls back to PLACEHOLDER_ICON. */
  logo?: string | null
  alt?: string
  size?: ToolLogoSize
  customSize?: number
  className?: string
  rounded?: boolean | 'full'
  maxSize?: number
  /**
   * Inverts the theme used for `-themed` icon variant selection. Useful when
   * the logo sits on a fixed-color container that doesn't follow the user's
   * theme — e.g. a always-white badge in a dark-mode dropdown, where a
   * light-variant (dark glyph) is needed for contrast.
   *
   * Only affects icons whose name ends in `-themed`; logos like
   * `logos:slack-icon` or `modulex:slack` (brand-color, no theme suffix)
   * are unaffected.
   */
  reverseTheme?: boolean
}

export const ToolLogo = memo(function ToolLogo({
  toolName,
  logo,
  alt,
  size = 'md',
  customSize,
  className,
  rounded = true,
  maxSize = MAX_LOGO_SIZE,
  reverseTheme = false
}: ToolLogoProps) {
  const resolvedTheme = useResolvedTheme()
  const theme = reverseTheme
    ? resolvedTheme === 'dark' ? 'light' : 'dark'
    : resolvedTheme
  const iconName = useMemo(
    () => resolveIconName(logo, theme),
    [logo, theme]
  )

  // Initial state: for modulex: icons, check our local JSON synchronously
  // — no dependency on Iconify's internal cache or HTTP machinery. For
  // remote prefixes (logos:, simple-icons:) the effect below loads them
  // async and flips ready when done.
  const effectiveCustomSize = customSize
    ? Math.min(customSize, maxSize)
    : undefined
  const sizeClass = effectiveCustomSize ? undefined : sizeClasses[size]

  const roundedClass =
    rounded === 'full' ? 'rounded-full' : rounded ? 'rounded' : ''

  return (
    <div
      className={cn(
        'relative flex shrink-0 items-center justify-center overflow-hidden text-foreground',
        sizeClass,
        roundedClass,
        className
      )}
      style={
        effectiveCustomSize
          ? { width: effectiveCustomSize, height: effectiveCustomSize }
          : undefined
      }
    >
      {names.has(iconName) ? <Icon
        icon={iconName}
        aria-label={alt || toolName}
        className="h-full w-full"
      /> : <Blocks aria-label={alt || toolName} className="h-full w-full" />}
    </div>
  )
})
