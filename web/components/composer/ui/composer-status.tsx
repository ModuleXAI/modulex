'use client'

/**
 * Composer status primitives.
 *
 * One source of truth for the (icon, label, tone) tuple that every transcript
 * surface uses to signal run/tool/echo state. Keeps non-color-only contract
 * across the chat by always pairing the dot with a text label (sr-only or
 * visible depending on context).
 */

import { CheckCircle2, Loader2, MinusCircle, Pause, XCircle } from 'lucide-react'
import { cn } from '@/lib/utils'

export type ComposerStatusKind =
  | 'idle'
  | 'queued'
  | 'running'
  | 'streaming'
  | 'completed'
  | 'failed'
  | 'cancelled'
  | 'interrupted'
  | 'skipped'

interface StatusVisual {
  Icon: typeof CheckCircle2
  label: string
  /** Maps to a tone class set below. */
  tone: 'neutral' | 'progress' | 'success' | 'failure' | 'pause' | 'muted'
  /** Whether the icon should spin when motion is allowed. */
  spinning?: boolean
}

const STATUS: Record<ComposerStatusKind, StatusVisual> = {
  idle:        { Icon: MinusCircle,  label: 'Idle',        tone: 'neutral'  },
  queued:      { Icon: Pause,        label: 'Queued',      tone: 'muted'    },
  running:     { Icon: Loader2,      label: 'Running',     tone: 'progress', spinning: true },
  streaming:   { Icon: Loader2,      label: 'Streaming',   tone: 'progress', spinning: true },
  completed:   { Icon: CheckCircle2, label: 'Completed',   tone: 'success'  },
  failed:      { Icon: XCircle,      label: 'Failed',      tone: 'failure'  },
  cancelled:   { Icon: MinusCircle,  label: 'Cancelled',   tone: 'muted'    },
  interrupted: { Icon: Pause,        label: 'Interrupted', tone: 'pause'    },
  skipped:     { Icon: MinusCircle,  label: 'Skipped',     tone: 'muted'    },
}

const TONE_TEXT: Record<StatusVisual['tone'], string> = {
  neutral:  'text-muted-foreground',
  progress: 'text-muted-foreground',
  success:  'text-(--status-success-1)',
  failure:  'text-destructive',
  pause:    'text-(--composer-badge-pending-fg)',
  muted:    'text-muted-foreground',
}

const TONE_DOT: Record<StatusVisual['tone'], string> = {
  neutral:  'bg-muted-foreground/40',
  progress: 'bg-(--composer-dot-pending)',
  success:  'bg-(--composer-dot-success)',
  failure:  'bg-destructive',
  pause:    'bg-(--composer-dot-pending)',
  muted:    'bg-muted-foreground/30',
}

const TONE_BADGE: Record<StatusVisual['tone'], string> = {
  neutral:  'text-muted-foreground bg-(--bg-elevated) border-(--border-subtle)',
  progress: 'text-muted-foreground bg-(--bg-elevated) border-(--border-subtle)',
  success:  'text-(--status-success-1) bg-(--status-success-0) border-(--status-success-br)',
  failure:  'text-destructive bg-destructive/10 border-destructive/30',
  pause:    'text-(--composer-badge-pending-fg) bg-transparent border-(--composer-badge-pending-border)',
  muted:    'text-muted-foreground bg-(--bg-surface) border-(--border-subtle)',
}

export function getStatusVisual(kind: ComposerStatusKind) {
  return STATUS[kind]
}

/**
 * Compact status dot used as a leading visual on tool/event rows.
 * Always renders a paired sr-only label so screen readers don't rely on color.
 */
export function ComposerStatusDot({
  kind,
  className,
  size = 'sm',
}: {
  kind: ComposerStatusKind
  className?: string
  size?: 'sm' | 'md'
}) {
  const visual = STATUS[kind]
  const dim = size === 'md' ? 'h-2 w-2' : 'h-1.5 w-1.5'
  return (
    <span
      role="status"
      aria-label={visual.label}
      className={cn('inline-flex items-center justify-center flex-shrink-0', className)}
    >
      <span aria-hidden="true" className={cn('rounded-full', dim, TONE_DOT[visual.tone])} />
    </span>
  )
}

/**
 * Status icon + visible label. Used inside cards / footers where the status
 * deserves more presence than a dot.
 */
export function ComposerStatusLabel({
  kind,
  className,
  hideLabelOnSuccess = false,
}: {
  kind: ComposerStatusKind
  className?: string
  hideLabelOnSuccess?: boolean
}) {
  const visual = STATUS[kind]
  const labelHidden = hideLabelOnSuccess && visual.tone === 'success'
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 text-xs leading-none',
        TONE_TEXT[visual.tone],
        className
      )}
    >
      <visual.Icon
        size={12}
        strokeWidth={1.5}
        aria-hidden="true"
        className={cn('flex-shrink-0', visual.spinning && 'motion-safe:animate-spin')}
      />
      <span className={labelHidden ? 'sr-only' : undefined}>{visual.label}</span>
    </span>
  )
}

/**
 * Pill-style status badge for headers and inline summaries.
 */
export function ComposerStatusBadge({
  kind,
  label,
  className,
}: {
  kind: ComposerStatusKind
  label?: string
  className?: string
}) {
  const visual = STATUS[kind]
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 rounded-[5px] border px-[7px] py-[3px] text-2xs font-mono leading-[14.5px]',
        TONE_BADGE[visual.tone],
        className
      )}
    >
      <visual.Icon
        size={10}
        strokeWidth={1.75}
        aria-hidden="true"
        className={cn('flex-shrink-0', visual.spinning && 'motion-safe:animate-spin')}
      />
      <span>{label ?? visual.label}</span>
    </span>
  )
}
