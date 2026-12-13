'use client'

import { useEffect, useState } from 'react'
import { ToolLogo } from '@/components/ui/tool-logo'
import {
  COMPOSER_STARTERS,
  pickComposerStarters,
  type ComposerStarter,
} from '@/components/composer/composer-starters'
import { cn } from '@/lib/utils'

const STARTER_COUNT = 3
const STARTER_ROW_PX = 36
const STARTER_GAP_PX = 6
const STARTER_LIST_MIN_HEIGHT =
  STARTER_COUNT * STARTER_ROW_PX + (STARTER_COUNT - 1) * STARTER_GAP_PX

interface ComposerEmptyStateProps {
  title?: string
  description?: string
  onSuggestion?: (text: string) => void
  className?: string
}

export function ComposerEmptyState({
  title = 'What should we build?',
  description = 'Choose a starting point or describe the workflow you have in mind.',
  onSuggestion,
  className,
}: ComposerEmptyStateProps) {
  const [starters, setStarters] = useState<ComposerStarter[]>([])

  useEffect(() => {
    const frame = requestAnimationFrame(() => {
      setStarters(pickComposerStarters(COMPOSER_STARTERS, STARTER_COUNT))
    })

    return () => cancelAnimationFrame(frame)
  }, [])

  return (
    <div
      className={cn(
        'flex min-h-[320px] w-full flex-col items-center justify-center gap-4 py-8 text-center',
        className
      )}
      data-composer-empty=""
    >
      <div className="max-w-[18rem] space-y-1.5">
        <p className="text-sm font-medium text-foreground">{title}</p>
        <p className="text-xs leading-relaxed text-(--peek-muted)">
          {description}
        </p>
      </div>

      <ul
        aria-label="Workflow starters"
        className="flex w-full flex-col gap-1.5"
        style={{ minHeight: STARTER_LIST_MIN_HEIGHT }}
      >
        {starters.map((starter, index) => (
          <li key={starter.slug}>
            <button
              type="button"
              aria-label={`${starter.integration}: ${starter.label}`}
              onClick={() => onSuggestion?.(starter.prompt)}
              className={cn(
                'surface-trigger flex h-9 w-full items-center gap-2.5 rounded-[8px] px-2.5 text-left',
                'motion-safe:animate-in motion-safe:fade-in-0 motion-safe:slide-in-from-bottom-1 motion-safe:duration-300'
              )}
              style={{ animationDelay: `${index * 40}ms` }}
            >
              <span
                aria-hidden="true"
                className="flex size-4 shrink-0 items-center justify-center"
              >
                <ToolLogo
                  toolName={starter.slug}
                  logo={starter.logo}
                  size="md"
                  rounded={false}
                />
              </span>

              <span className="min-w-0 flex-1 truncate text-xs font-medium leading-4 text-foreground">
                {starter.label}
              </span>
            </button>
          </li>
        ))}
      </ul>
    </div>
  )
}
