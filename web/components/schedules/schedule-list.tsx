'use client'

import { useMemo } from 'react'
import { motion } from 'motion/react'
import cronstrue from 'cronstrue'
import { format } from 'date-fns'
import {
  Clock,
  Play,
  Pause,
  Trash2,
  Edit2,
  History,
  Loader2,
  MoreHorizontal,
  CheckCircle2,
  XCircle,
  AlertCircle,
  Timer,
  Calendar,
} from 'lucide-react'
import { cn } from '@/lib/utils'
import {
  statusDotClass,
  statusTextClass,
  successRateKind,
  type StatusKind,
} from '@/lib/status-styles'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from '@/components/ui/tooltip'
import type { Schedule, RunStatus } from '@/types/schedules'

interface ScheduleListProps {
  schedules: Schedule[]
  loading?: boolean
  canEdit?: boolean
  onEdit?: (schedule: Schedule) => void
  onPause?: (schedule: Schedule) => void
  onResume?: (schedule: Schedule) => void
  onDelete?: (schedule: Schedule) => void
  onViewHistory?: (schedule: Schedule) => void
  actionLoading?: string | null  // schedule id that is loading
}

const RUN_STATUS_META: Record<RunStatus | 'null', { icon: React.ElementType; kind: StatusKind; label: string }> = {
  pending: { icon: Clock, kind: 'pending', label: 'Pending' },
  running: { icon: Loader2, kind: 'processing', label: 'Running' },
  succeeded: { icon: CheckCircle2, kind: 'success', label: 'Succeeded' },
  failed: { icon: XCircle, kind: 'error', label: 'Failed' },
  cancelled: { icon: AlertCircle, kind: 'archived', label: 'Cancelled' },
  null: { icon: Clock, kind: 'pending', label: 'Never run' },
}

function formatRelativeTime(dateString: string | null): string {
  if (!dateString) return 'Never'

  const date = new Date(dateString)
  const now = new Date()
  const diffMs = now.getTime() - date.getTime()
  const diffMins = Math.floor(diffMs / 60000)
  const diffHours = Math.floor(diffMins / 60)
  const diffDays = Math.floor(diffHours / 24)

  // Future dates
  if (diffMs < 0) {
    const futureMins = Math.abs(diffMins)
    const futureHours = Math.floor(futureMins / 60)
    const futureDays = Math.floor(futureHours / 24)

    if (futureMins < 1) return 'in a moment'
    if (futureMins < 60) return `in ${futureMins}m`
    if (futureHours < 24) return `in ${futureHours}h`
    if (futureDays < 7) return `in ${futureDays}d`
    return format(date, 'd MMM, HH:mm')
  }

  // Past dates
  if (diffMins < 1) return 'just now'
  if (diffMins < 60) return `${diffMins}m ago`
  if (diffHours < 24) return `${diffHours}h ago`
  if (diffDays < 7) return `${diffDays}d ago`
  return format(date, 'd MMM, HH:mm')
}

function getScheduleDescription(schedule: Schedule): string {
  if (schedule.schedule_type === 'cron' && schedule.cron_expression) {
    try {
      return cronstrue.toString(schedule.cron_expression, { use24HourTimeFormat: true })
    } catch {
      return schedule.cron_expression
    }
  }

  if (schedule.schedule_type === 'interval' && schedule.interval_seconds) {
    const seconds = schedule.interval_seconds
    if (seconds < 60) return `Every ${seconds} seconds`
    if (seconds < 3600) return `Every ${Math.floor(seconds / 60)} minutes`
    if (seconds < 86400) return `Every ${Math.floor(seconds / 3600)} hours`
    return `Every ${Math.floor(seconds / 86400)} days`
  }

  return 'Unknown schedule'
}

function ScheduleListItem({
  schedule,
  canEdit,
  onEdit,
  onPause,
  onResume,
  onDelete,
  onViewHistory,
  isLoading,
}: {
  schedule: Schedule
  canEdit: boolean
  onEdit?: (schedule: Schedule) => void
  onPause?: (schedule: Schedule) => void
  onResume?: (schedule: Schedule) => void
  onDelete?: (schedule: Schedule) => void
  onViewHistory?: (schedule: Schedule) => void
  isLoading: boolean
}) {
  const statusInfo = RUN_STATUS_META[schedule.last_run_status || 'null']
  const StatusIcon = statusInfo.icon
  const scheduleDesc = useMemo(() => getScheduleDescription(schedule), [schedule])
  const successRate = schedule.total_runs > 0
    ? Math.round((schedule.successful_runs / schedule.total_runs) * 100)
    : null

  return (
    <motion.div
      initial={{ opacity: 0, y: 5 }}
      animate={{ opacity: 1, y: 0 }}
      exit={{ opacity: 0, y: -5 }}
      className={cn(
        'flex items-start gap-3 p-3 rounded-lg border transition-colors',
        schedule.is_active
          ? 'bg-card border-fill-2 hover:bg-fill-2'
          : 'bg-fill-3 border-fill-3'
      )}
    >
      {/* Status Indicator */}
      <div className="shrink-0 mt-0.5">
        {schedule.is_active ? (
          <div className={cn('w-2 h-2 rounded-full animate-pulse', statusDotClass.success)} />
        ) : (
          <div className="w-2 h-2 rounded-full bg-muted-foreground/40" />
        )}
      </div>

      {/* Content */}
      <div className="flex-1 min-w-0 space-y-1.5">
        <div className="flex items-center gap-2">
          <span className="text-xs font-medium truncate">{schedule.name}</span>
          {!schedule.is_active && (
            <Badge variant="deprecated" className="rounded px-1.5 py-0.5 font-mono text-xs font-medium uppercase">
              Paused
            </Badge>
          )}
        </div>

        {/* Schedule Description */}
        <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
          {schedule.schedule_type === 'cron' ? (
            <Calendar size={14} strokeWidth={1.5} className="shrink-0" />
          ) : (
            <Timer size={14} strokeWidth={1.5} className="shrink-0" />
          )}
          <span className="truncate">{scheduleDesc}</span>
        </div>

        {/* Stats Row */}
        <div className="flex items-center gap-3 text-xs text-muted-foreground/80">
          {/* Next Run */}
          {schedule.is_active && schedule.next_run_at && (
            <TooltipProvider>
              <Tooltip>
                <TooltipTrigger asChild>
                  <div className="flex items-center gap-1">
                    <Clock size={14} strokeWidth={1.5} />
                    <span>Next: {formatRelativeTime(schedule.next_run_at)}</span>
                  </div>
                </TooltipTrigger>
                <TooltipContent side="bottom" className="text-xs font-mono">
                  {schedule.next_run_at
                    ? format(new Date(schedule.next_run_at), 'd MMM yyyy, HH:mm')
                    : 'Not scheduled'}
                </TooltipContent>
              </Tooltip>
            </TooltipProvider>
          )}

          {/* Last Run Status */}
          {schedule.last_run_at && (
            <TooltipProvider>
              <Tooltip>
                <TooltipTrigger asChild>
                  <div className="flex items-center gap-1">
                    <StatusIcon size={14} strokeWidth={1.5} className={cn(statusTextClass[statusInfo.kind], schedule.last_run_status === 'running' && 'animate-spin')} />
                    <span>{formatRelativeTime(schedule.last_run_at)}</span>
                  </div>
                </TooltipTrigger>
                <TooltipContent side="bottom" className="text-xs">
                  Last run: {statusInfo.label}
                </TooltipContent>
              </Tooltip>
            </TooltipProvider>
          )}

          {/* Success Rate */}
          {successRate !== null && (
            <span className={cn(
              'tabular-nums',
              statusTextClass[successRateKind(successRate)]
            )}>
              {successRate}% success
            </span>
          )}
        </div>
      </div>

      {/* Actions */}
      <div className="shrink-0">
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              aria-label="Schedule actions"
              className="h-7 w-7"
              disabled={isLoading}
            >
              {isLoading ? (
                <Loader2 size={14} strokeWidth={1.5} className="motion-safe:animate-spin" aria-hidden="true" />
              ) : (
                <MoreHorizontal size={14} strokeWidth={1.5} aria-hidden="true" />
              )}
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" className="w-40">
            <DropdownMenuItem
              onClick={() => onViewHistory?.(schedule)}
              className="text-xs"
            >
              <History size={14} strokeWidth={1.5} className="mr-2" />
              View history
            </DropdownMenuItem>

            {canEdit && (
              <>
                <DropdownMenuItem
                  onClick={() => onEdit?.(schedule)}
                  className="text-xs"
                >
                  <Edit2 size={14} strokeWidth={1.5} className="mr-2" />
                  Edit
                </DropdownMenuItem>

                {schedule.is_active ? (
                  <DropdownMenuItem
                    onClick={() => onPause?.(schedule)}
                    className="text-xs"
                  >
                    <Pause size={14} strokeWidth={1.5} className="mr-2" />
                    Pause
                  </DropdownMenuItem>
                ) : (
                  <DropdownMenuItem
                    onClick={() => onResume?.(schedule)}
                    className="text-xs"
                  >
                    <Play size={14} strokeWidth={1.5} className="mr-2" />
                    Resume
                  </DropdownMenuItem>
                )}

                <DropdownMenuSeparator />

                <DropdownMenuItem
                  onClick={() => onDelete?.(schedule)}
                  className="text-xs text-destructive focus:text-destructive"
                >
                  <Trash2 size={14} strokeWidth={1.5} className="mr-2" />
                  Delete
                </DropdownMenuItem>
              </>
            )}
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    </motion.div>
  )
}

export function ScheduleList({
  schedules,
  loading = false,
  canEdit = false,
  onEdit,
  onPause,
  onResume,
  onDelete,
  onViewHistory,
  actionLoading,
}: ScheduleListProps) {
  if (loading) {
    return (
      <div className="flex items-center justify-center py-8">
        <Loader2 size={14} strokeWidth={1.5} className="animate-spin text-muted-foreground" />
      </div>
    )
  }

  if (schedules.length === 0) {
    return (
      <div className="flex flex-col items-center justify-center py-10 text-muted-foreground">
        <Clock className="h-8 w-8 mb-3 opacity-30" />
        <span className="text-xs">No schedules yet</span>
        <span className="text-xs text-muted-foreground mt-1">
          Create a schedule to run this workflow automatically
        </span>
      </div>
    )
  }

  return (
    <div className="space-y-2">
      {schedules.map((schedule) => (
        <ScheduleListItem
          key={schedule.id}
          schedule={schedule}
          canEdit={canEdit}
          onEdit={onEdit}
          onPause={onPause}
          onResume={onResume}
          onDelete={onDelete}
          onViewHistory={onViewHistory}
          isLoading={actionLoading === schedule.id}
        />
      ))}
    </div>
  )
}
