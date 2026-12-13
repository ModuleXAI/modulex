// Modified for the self-hosted version of ModuleX.
'use client'

import { useEffect, useMemo, useState, type ReactNode } from 'react'
import { useUser } from '@/lib/auth/local-user'
import { CornerDownLeft } from 'lucide-react'
import { ToolLogo } from '@/components/ui/tool-logo'
import { cn } from '@/lib/utils'
import {
  ASSISTANT_STARTERS,
  pickStarters,
  type AssistantStarter,
} from './assistant-starters'

// How many starters to surface per empty-state entry (the brief allows 3–5).
const STARTER_COUNT = 4
// Resting height of the starter grid (≈ STARTER_COUNT compact rows + gaps),
// reserved up front so the chips fading in after mount never nudge the centered
// composer. Verified against the rendered row height.
const STARTER_ROW_PX = 36
const STARTER_GAP_PX = 6
const STARTER_GRID_MIN_HEIGHT =
  STARTER_COUNT * STARTER_ROW_PX + (STARTER_COUNT - 1) * STARTER_GAP_PX

interface AssistantEmptyStateProps {
  /** Pre-fills the composer with the chosen starter (does not auto-send). */
  onSuggestion: (text: string) => void
  /** The composer input — rendered between the greeting and the starters. */
  children: ReactNode
  className?: string
}

export function AssistantEmptyState({
  onSuggestion,
  children,
  className,
}: AssistantEmptyStateProps) {
  const { user, isLoaded } = useUser()

  // Prefer the given name; fall back through username → email local-part →
  // "there" so the greeting always reads naturally. Gated on `isLoaded` at the
  // render site so it never flashes a fallback and then snaps to the real name.
  const firstName = useMemo(() => {
    if (!user) return null
    return (
      user.firstName ||
      user.username ||
      user.primaryEmailAddress?.emailAddress?.split('@')[0] ||
      'there'
    )
  }, [user])

  // Chosen after mount only — keeps SSR and the first client render in sync
  // (no Math.random during render) and re-randomizes on every (re)entry. The
  // rAF defers the pick past paint, so the chips fade in over the reserved space.
  const [starters, setStarters] = useState<AssistantStarter[]>([])
  useEffect(() => {
    const id = requestAnimationFrame(() =>
      setStarters(pickStarters(ASSISTANT_STARTERS, STARTER_COUNT))
    )
    return () => cancelAnimationFrame(id)
  }, [])

  return (
    <div
      className={cn(
        'flex min-h-full w-full flex-col items-center justify-center px-4 sm:px-6 py-10',
        className
      )}
    >
      <div className="flex w-full max-w-xl flex-col items-center gap-5">
        {/* Greeting — the landing's hero; sized above the composer to lead the
            visual hierarchy. Fixed height so the composer holds position while
            Clerk resolves the user and the line fades in. */}
        <div className="flex h-9 sm:h-10 items-center justify-center">
          {isLoaded && firstName && (
            <h1 className="max-w-full truncate text-[22px] sm:text-[26px] md:text-[28px] font-medium leading-tight tracking-[-0.02em] text-foreground motion-safe:animate-in motion-safe:fade-in-0 motion-safe:duration-300">
              Welcome, {firstName}
            </h1>
          )}
        </div>

        {/* Compact, centered composer. */}
        <div className="w-full">{children}</div>

        {/* Integration starters — height reserved so chips fading in don't shift
            the composer. */}
        <div
          role="group"
          aria-label="Suggested prompts"
          className="grid w-full gap-1.5"
          style={{ minHeight: STARTER_GRID_MIN_HEIGHT }}
        >
          {starters.map((starter, i) => (
            <button
              key={starter.text}
              type="button"
              onClick={() => onSuggestion(starter.text)}
              className={cn(
                'surface-trigger group/starter flex items-center gap-2.5 rounded-lg px-3 py-2 text-left',
                'text-xs leading-snug text-foreground',
                'motion-safe:animate-in motion-safe:fade-in-0 motion-safe:slide-in-from-bottom-1 motion-safe:duration-300'
              )}
              style={{ animationDelay: `${i * 40}ms` }}
            >
              <ToolLogo
                toolName={starter.slug}
                logo={starter.logo}
                size="md"
                className="flex-shrink-0"
              />
              <span className="min-w-0 flex-1 truncate">{starter.text}</span>
              <CornerDownLeft
                size={14}
                strokeWidth={1.5}
                aria-hidden="true"
                className="flex-shrink-0 text-(--text-muted) opacity-0 transition-opacity duration-fast group-hover/starter:opacity-100"
              />
            </button>
          ))}
        </div>
      </div>
    </div>
  )
}

export default AssistantEmptyState
