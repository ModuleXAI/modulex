'use client'

import {
  Clock,
  Loader2,
  CheckCircle2,
  XCircle,
  Ban,
  PauseCircle,
  MinusCircle,
  User,
  KeyRound,
  CalendarClock,
  Sparkles,
  FlaskConical,
} from 'lucide-react'
import { cn } from '@/lib/utils'
import type { WorkflowRunStatus, WorkflowRunTriggerType } from '@/types/workflow-runs'

// ── The single status-badge mapping for the 7 run statuses ──────────────────
//
// End-user labels are the FE's call (the backend stays English). Colors come
// from the sampled status ramp tokens in app/globals.css (--status-*-{0,1,br};
// new_design_samples/node_status_colors_*), superseding the former raw
// Tailwind emerald/blue/amber/red scales:
//   running → info   succeeded → success   failed → danger
//   interrupted → warning (HITL pause)   pending → pending
//   cancelled/skipped → neutral
//
// To re-label or re-colour a status, edit its row here — both the list row and
// the detail header read from this one map, so changes apply everywhere.
const RUN_STATUS_META: Record<
  WorkflowRunStatus,
  { icon: React.ElementType; color: string; bgColor: string; dotColor: string; border: string; label: string; spin?: boolean }
> = {
  pending: { icon: Clock, color: 'text-(--status-pending-1)', bgColor: 'bg-(--status-pending-0)', dotColor: 'bg-(--status-pending-1)', border: 'border-(--status-pending-br)', label: 'Pending' },
  running: { icon: Loader2, color: 'text-(--status-info-1)', bgColor: 'bg-(--status-info-0)', dotColor: 'bg-(--status-info-1)', border: 'border-(--status-info-br)', label: 'Running', spin: true },
  succeeded: { icon: CheckCircle2, color: 'text-(--status-success-1)', bgColor: 'bg-(--status-success-0)', dotColor: 'bg-(--status-success-1)', border: 'border-(--status-success-br)', label: 'Succeeded' },
  failed: { icon: XCircle, color: 'text-(--status-danger-1)', bgColor: 'bg-(--status-danger-0)', dotColor: 'bg-(--status-danger-1)', border: 'border-(--status-danger-br)', label: 'Failed' },
  cancelled: { icon: Ban, color: 'text-(--status-neutral-1)', bgColor: 'bg-(--status-neutral-0)', dotColor: 'bg-(--status-neutral-1)', border: 'border-(--status-neutral-br)', label: 'Cancelled' },
  // interrupted = a HITL pause waiting for user input — reads better as "Paused" to end-users.
  interrupted: { icon: PauseCircle, color: 'text-(--status-warning-1)', bgColor: 'bg-(--status-warning-0)', dotColor: 'bg-(--status-warning-1)', border: 'border-(--status-warning-br)', label: 'Paused' },
  skipped: { icon: MinusCircle, color: 'text-(--status-neutral-1)', bgColor: 'bg-(--status-neutral-0)', dotColor: 'bg-(--status-neutral-1)', border: 'border-(--status-neutral-br)', label: 'Skipped' },
}

const TRIGGER_TYPE_META: Record<
  WorkflowRunTriggerType,
  { icon: React.ElementType; label: string }
> = {
  manual: { icon: User, label: 'Manual' },
  api_key: { icon: KeyRound, label: 'API' },
  scheduled: { icon: CalendarClock, label: 'Scheduled' },
  composer: { icon: Sparkles, label: 'Composer' },
}

export function getRunStatusMeta(status: WorkflowRunStatus) {
  return RUN_STATUS_META[status]
}

export function getTriggerMeta(triggerType: WorkflowRunTriggerType) {
  return TRIGGER_TYPE_META[triggerType]
}

// A 7px status dot — the list-row lead glyph (replaces the tinted icon-square).
// Pulses while live (running/pending), static at terminal states.
export function WorkflowRunStatusDot({ status, className }: { status: WorkflowRunStatus; className?: string }) {
  const meta = RUN_STATUS_META[status]
  return (
    <span
      aria-hidden="true"
      className={cn(
        'size-[7px] rounded-full',
        meta.dotColor,
        (status === 'running' || status === 'pending') && 'motion-safe:animate-pulse',
        className
      )}
    />
  )
}

// Icon in a tinted square — the lead glyph on a run row / detail header.
export function WorkflowRunStatusIcon({
  status,
  className,
}: {
  status: WorkflowRunStatus
  className?: string
}) {
  const meta = RUN_STATUS_META[status]
  const Icon = meta.icon
  return (
    <div
      className={cn(
        'shrink-0 w-7 h-7 rounded-lg flex items-center justify-center',
        meta.bgColor,
        className
      )}
    >
      <Icon
        size={14}
        strokeWidth={1.5}
        aria-hidden="true"
        className={cn(meta.color, meta.spin && 'motion-safe:animate-spin')}
      />
    </div>
  )
}

// Status tag — soft fill, strong text, hairline tinted border (sampled badge
// anatomy; Inter prose label per the run-details references).
export function WorkflowRunStatusBadge({
  status,
  className,
}: {
  status: WorkflowRunStatus
  className?: string
}) {
  const meta = RUN_STATUS_META[status]
  return (
    <span
      className={cn(
        'inline-flex items-center rounded-md border px-2 py-0.5 text-xs font-medium',
        meta.bgColor,
        meta.color,
        meta.border,
        className
      )}
    >
      {meta.label}
    </span>
  )
}

// Small muted chip describing how the run was triggered.
export function WorkflowRunTriggerChip({
  triggerType,
  className,
}: {
  triggerType: WorkflowRunTriggerType
  className?: string
}) {
  const meta = TRIGGER_TYPE_META[triggerType]
  const Icon = meta.icon
  return (
    <span className={cn('inline-flex items-center gap-1 text-muted-foreground', className)}>
      <Icon size={12} strokeWidth={1.5} aria-hidden="true" />
      <span>{meta.label}</span>
    </span>
  )
}

// Marks a run that executed an inline/canvas schema (builder "Run" on the live,
// possibly-unsaved canvas) rather than a saved/deployed workflow — i.e. a test
// run. Driven by the backend `is_ad_hoc` flag.
export function WorkflowRunAdHocBadge({ className }: { className?: string }) {
  return (
    <span
      className={cn(
        'inline-flex items-center gap-1 text-xs font-mono font-medium uppercase px-1.5 py-0.5 rounded',
        'bg-fill-2 text-muted-foreground',
        className
      )}
      title="Ran an inline/unsaved canvas schema, not a deployed version"
    >
      <FlaskConical size={11} strokeWidth={1.5} aria-hidden="true" />
      Test run
    </span>
  )
}

export function formatRunDuration(seconds: number | null): string {
  if (seconds === null || seconds === undefined) return '—'
  if (seconds < 60) return `${Math.round(seconds)}s`
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ${Math.round(seconds % 60)}s`
  return `${Math.floor(seconds / 3600)}h ${Math.floor((seconds % 3600) / 60)}m`
}

// Compact relative time for run rows; falls back to an absolute date past 7 days.
export function formatRelativeTime(dateString: string | null): string {
  if (!dateString) return '—'

  const date = new Date(dateString)
  const now = new Date()
  const diffMs = now.getTime() - date.getTime()
  const diffMins = Math.floor(diffMs / 60000)
  const diffHours = Math.floor(diffMins / 60)
  const diffDays = Math.floor(diffHours / 24)

  if (diffMs < 0) return 'just now'
  if (diffMins < 1) return 'just now'
  if (diffMins < 60) return `${diffMins}m ago`
  if (diffHours < 24) return `${diffHours}h ago`
  if (diffDays < 7) return `${diffDays}d ago`
  return new Intl.DateTimeFormat(undefined, { day: 'numeric', month: 'short', year: 'numeric' }).format(date)
}

// Full timestamp for the detail timing block.
export function formatAbsoluteTime(dateString: string | null): string {
  if (!dateString) return '—'
  return new Intl.DateTimeFormat(undefined, {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false,
  }).format(new Date(dateString))
}
