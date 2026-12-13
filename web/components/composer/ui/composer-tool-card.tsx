'use client'

/**
 * Generic tool / event card chrome.
 *
 * Used for: inline tool calls, HITL prompts, workflow-change summaries — any
 * transcript surface that needs a "tool row" structure (status + label +
 * collapsible body). The reference's `ToolCallCard` pattern from
 * `master_ui_reference.md` §6.
 *
 * Anatomy:
 *
 *   [dot] [label]                    [trailing] [chevron?]
 *         [optional summary]
 *   ── (when expanded) ──
 *         <body slot>
 */

import { useState, type ReactNode } from 'react'
import { ChevronRight } from 'lucide-react'
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from '@/components/ui/collapsible'
import { cn } from '@/lib/utils'
import { ComposerStatusDot, type ComposerStatusKind } from './composer-status'

type CardVariant = 'inline' | 'card'
type CardTone = 'default' | 'prompt' | 'destructive' | 'success' | 'muted'

interface ComposerToolCardProps {
  /** Status drives the leading dot color and an aria-label fallback. */
  status: ComposerStatusKind
  /** Primary label — tool name, prompt heading, etc. */
  label: ReactNode
  /** One-line summary shown under the label, e.g. first input argument. */
  summary?: ReactNode
  /** Trailing slot shown right of the label — usually a small badge. */
  trailing?: ReactNode
  /** Body content shown inside the expandable region. */
  body?: ReactNode
  /** Footer rendered below the body when expanded. */
  footer?: ReactNode
  /** When false, hides the chevron and renders the body always-visible. */
  collapsible?: boolean
  defaultOpen?: boolean
  /** Card chrome variant. `inline` is the bullet-style transcript row. */
  variant?: CardVariant
  tone?: CardTone
  className?: string
  /** Forwarded onto the root for testing. */
  testId?: string
}

const TONE_BORDER: Record<CardTone, string> = {
  default:     'border-(--border-subtle)',
  prompt:      'border-(--status-pending-br)',
  destructive: 'border-destructive/30',
  success:     'border-(--status-success-br)',
  muted:       'border-(--border-subtle)',
}

const TONE_BG: Record<CardTone, string> = {
  default:     'bg-card',
  prompt:      'bg-card',
  destructive: 'bg-destructive/2',
  success:     'bg-(--status-success-0)',
  muted:       'bg-(--bg-surface)',
}

export function ComposerToolCard({
  status,
  label,
  summary,
  trailing,
  body,
  footer,
  collapsible = true,
  defaultOpen = false,
  variant = 'inline',
  tone = 'default',
  className,
  testId,
}: ComposerToolCardProps) {
  const [open, setOpen] = useState(defaultOpen)
  const hasBody = !!body || !!footer
  const isCard = variant === 'card'

  // -- Shared header bar
  const header = (
    <div
      className={cn(
        'flex items-start gap-2 min-w-0 text-left',
        isCard ? 'px-3 py-2' : 'py-0.5 px-1 -mx-1 rounded-sm'
      )}
    >
      <ComposerStatusDot kind={status} className="mt-1.5" />
      <div className="flex-1 min-w-0">
        <div className="flex items-baseline gap-2 min-w-0">
          <span
            className={cn(
              'truncate min-w-0 flex-1',
              isCard
                ? 'text-[12.5px] font-medium text-foreground'
                : 'text-xs text-foreground font-mono'
            )}
          >
            {label}
          </span>
          {trailing}
        </div>
        {summary && (
          <div
            className={cn(
              'truncate text-xs text-muted-foreground/80',
              isCard ? 'mt-0.5' : 'mt-px font-mono'
            )}
          >
            {summary}
          </div>
        )}
      </div>
      {collapsible && hasBody && (
        <ChevronRight
          aria-hidden="true"
          size={12}
          strokeWidth={1.5}
          className={cn(
            'mt-1.5 text-muted-foreground/50 transition-transform flex-shrink-0',
            open && 'rotate-90'
          )}
        />
      )}
    </div>
  )

  // -- Body container
  const bodySlot = hasBody && (
    <div
      className={cn(
        'min-w-0 max-w-full',
        isCard
          ? 'px-3 pb-2.5 pt-1 space-y-2 border-t border-(--border-subtle)'
          : 'ml-4 pl-2 border-l border-(--border-subtle) mt-1 space-y-1.5'
      )}
    >
      {body}
      {footer}
    </div>
  )

  // -- Root chrome
  const rootClass = cn(
    'group/tool-card text-foreground min-w-0 max-w-full',
    isCard && cn('rounded-md border', TONE_BORDER[tone], TONE_BG[tone]),
    className
  )

  if (!collapsible || !hasBody) {
    return (
      <div className={rootClass} data-tool-status={status} data-testid={testId}>
        {header}
        {bodySlot}
      </div>
    )
  }

  return (
    <Collapsible
      open={open}
      onOpenChange={setOpen}
      className={rootClass}
      data-tool-status={status}
      data-testid={testId}
    >
      <CollapsibleTrigger
        className={cn(
          'w-full text-left',
          isCard
            ? 'hover:bg-fill-2 focus-visible:bg-fill-2 focus-visible:outline-hidden rounded-t-md'
            : 'hover:bg-fill-2 focus-visible:bg-fill-2 focus-visible:outline-hidden rounded-sm transition-colors'
        )}
      >
        {header}
      </CollapsibleTrigger>
      <CollapsibleContent>{bodySlot}</CollapsibleContent>
    </Collapsible>
  )
}
