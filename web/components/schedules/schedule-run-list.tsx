'use client'

import { useState, useEffect, useCallback } from 'react'
import { motion } from 'motion/react'
import {
  ArrowLeft,
  Clock,
  Loader2,
  CheckCircle2,
  XCircle,
  AlertCircle,
  RotateCcw,
  Timer,
  TrendingUp,
  Activity,
} from 'lucide-react'
import { toast } from 'sonner'
import { cn } from '@/lib/utils'
import {
  statusBadgeClass,
  statusTextClass,
  successRateKind,
  type StatusKind,
} from '@/lib/status-styles'
import { Button } from '@/components/ui/button'
import { ScrollArea } from '@/components/ui/scroll-area'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import {
  Tooltip,
  TooltipContent,
  TooltipProvider,
  TooltipTrigger,
} from '@/components/ui/tooltip'
import { schedulesAPI } from '@/lib/api/schedules'
import type { Schedule, ScheduleRun, ScheduleStats, RunStatus } from '@/types/schedules'

interface ScheduleRunListProps {
  schedule: Schedule
  canEdit?: boolean
  onBack?: () => void
}

const RUN_STATUS_META: Record<RunStatus, { icon: React.ElementType; kind: StatusKind; label: string }> = {
  pending: { icon: Clock, kind: 'pending', label: 'Pending' },
  running: { icon: Loader2, kind: 'processing', label: 'Running' },
  succeeded: { icon: CheckCircle2, kind: 'success', label: 'Succeeded' },
  failed: { icon: XCircle, kind: 'error', label: 'Failed' },
  cancelled: { icon: AlertCircle, kind: 'archived', label: 'Cancelled' },
}

function formatDuration(seconds: number | null): string {
  if (seconds === null || seconds === undefined) return '-'
  if (seconds < 60) return `${seconds}s`
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ${seconds % 60}s`
  return `${Math.floor(seconds / 3600)}h ${Math.floor((seconds % 3600) / 60)}m`
}

function RunListItem({
  run,
  canRetry,
  onRetry,
  isRetrying,
}: {
  run: ScheduleRun
  canRetry: boolean
  onRetry?: (run: ScheduleRun) => void
  isRetrying: boolean
}) {
  const statusInfo = RUN_STATUS_META[run.status]
  const StatusIcon = statusInfo.icon
  const canTriggerRetry = canRetry && (run.status === 'failed' || run.status === 'cancelled')

  return (
    <motion.div
      initial={{ opacity: 0, y: 5 }}
      animate={{ opacity: 1, y: 0 }}
      className="flex items-center gap-3 p-3 rounded-lg border border-fill-2 bg-fill-3"
    >
      {/* Status Icon */}
      <div className={cn('shrink-0 w-7 h-7 rounded-lg flex items-center justify-center', statusBadgeClass[statusInfo.kind])}>
        <StatusIcon size={16} strokeWidth={1.5} className={cn(statusTextClass[statusInfo.kind], run.status === 'running' && 'animate-spin')} />
      </div>

      {/* Content */}
      <div className="flex-1 min-w-0 space-y-1">
        <div className="flex items-center gap-2">
          <span className="text-xs font-mono font-medium tabular-nums">
            {new Intl.DateTimeFormat(undefined, { day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }).format(new Date(run.scheduled_at))}
          </span>
          <span className={cn('text-xs font-mono font-medium uppercase px-1.5 py-0.5 rounded', statusBadgeClass[statusInfo.kind])}>
            {statusInfo.label}
          </span>
        </div>

        <div className="flex items-center gap-3 text-xs font-mono text-muted-foreground">
          {/* Duration */}
          {run.duration_seconds !== null && (
            <div className="flex items-center gap-1">
              <Timer size={14} strokeWidth={1.5} />
              <span>{formatDuration(run.duration_seconds)}</span>
            </div>
          )}

          {/* Triggered By */}
          <span className="capitalize">{run.triggered_by}</span>

          {/* Error Message */}
          {run.error_message && (
            <TooltipProvider>
              <Tooltip>
                <TooltipTrigger asChild>
                  <span className="text-destructive truncate max-w-[150px] cursor-help">
                    {run.error_message}
                  </span>
                </TooltipTrigger>
                <TooltipContent side="bottom" className="max-w-[300px] text-xs">
                  {run.error_message}
                </TooltipContent>
              </Tooltip>
            </TooltipProvider>
          )}
        </div>
      </div>

      {/* Retry Button */}
      {canTriggerRetry && (
        <Button
          type="button"
          variant="ghost"
          size="icon"
          aria-label={isRetrying ? 'Retrying run' : 'Retry run'}
          onClick={() => onRetry?.(run)}
          disabled={isRetrying}
          className="h-7 w-7 shrink-0"
        >
          {isRetrying ? (
            <Loader2 size={14} strokeWidth={1.5} className="motion-safe:animate-spin" aria-hidden="true" />
          ) : (
            <RotateCcw size={14} strokeWidth={1.5} aria-hidden="true" />
          )}
        </Button>
      )}
    </motion.div>
  )
}

export function ScheduleRunList({
  schedule,
  canEdit = false,
  onBack,
}: ScheduleRunListProps) {
  const [runs, setRuns] = useState<ScheduleRun[]>([])
  const [stats, setStats] = useState<ScheduleStats | null>(null)
  const [loading, setLoading] = useState(true)
  const [statusFilter, setStatusFilter] = useState<RunStatus | 'all'>('all')
  const [retrying, setRetrying] = useState<string | null>(null)
  const [offset, setOffset] = useState(0)
  const [total, setTotal] = useState(0)
  const limit = 20

  const fetchData = useCallback(async () => {
    setLoading(true)
    try {
      const [runsResponse, statsResponse] = await Promise.all([
        schedulesAPI.getRuns(schedule.id, {
          status: statusFilter === 'all' ? undefined : statusFilter,
          limit,
          offset,
        }),
        schedulesAPI.getStats(schedule.id, { days: 7 }),
      ])
      setRuns(runsResponse.runs)
      setTotal(runsResponse.total)
      setStats(statsResponse)
    } catch (error: any) {
      toast.error('Failed to load run history', { description: error?.message })
    } finally {
      setLoading(false)
    }
  }, [schedule.id, statusFilter, offset])

  useEffect(() => {
    fetchData()
  }, [fetchData])

  const handleRetry = async (run: ScheduleRun) => {
    setRetrying(run.id)
    try {
      await schedulesAPI.retryRun(schedule.id, run.id)
      toast.success('Retry scheduled')
      fetchData()
    } catch (error: any) {
      toast.error('Failed to retry run', { description: error?.message })
    } finally {
      setRetrying(null)
    }
  }

  const handleFilterChange = (value: string) => {
    setStatusFilter(value as RunStatus | 'all')
    setOffset(0)
  }

  const hasNextPage = offset + limit < total
  const hasPrevPage = offset > 0

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="px-4 py-3 border-b border-fill-2 flex items-center gap-3 shrink-0">
        <Button
          type="button"
          variant="ghost"
          size="icon"
          aria-label="Back"
          onClick={onBack}
          className="h-7 w-7 shrink-0"
        >
          <ArrowLeft size={16} strokeWidth={1.5} aria-hidden="true" />
        </Button>
        <div className="flex-1 min-w-0">
          <h3 className="text-sm font-semibold truncate">{schedule.name}</h3>
          <p className="text-xs text-muted-foreground">Run History</p>
        </div>
      </div>

      {/* Stats Summary */}
      {stats && !loading && (
        <div className="px-4 py-3 border-b border-fill-3 bg-fill-3 shrink-0">
          <div className="grid grid-cols-3 gap-4">
            <div className="space-y-0.5">
              <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                <Activity size={14} strokeWidth={1.5} aria-hidden="true" />
                <span>Total Runs</span>
              </div>
              <p className="text-sm font-semibold tabular-nums">{stats.total_runs}</p>
            </div>
            <div className="space-y-0.5">
              <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                <TrendingUp size={14} strokeWidth={1.5} aria-hidden="true" />
                <span>Success Rate</span>
              </div>
              <p className={cn(
                'text-sm font-semibold tabular-nums',
                statusTextClass[successRateKind(stats.success_rate)]
              )}>
                {stats.success_rate.toFixed(0)}%
              </p>
            </div>
            <div className="space-y-0.5">
              <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                <Timer size={14} strokeWidth={1.5} aria-hidden="true" />
                <span>Avg Duration</span>
              </div>
              <p className="text-sm font-semibold">
                {formatDuration(stats.avg_duration_seconds)}
              </p>
            </div>
          </div>
        </div>
      )}

      {/* Filter */}
      <div className="px-4 py-2 border-b border-fill-3 flex items-center justify-between shrink-0">
        <span className="text-xs text-muted-foreground uppercase tracking-wider">
          {total} runs
        </span>
        <Select value={statusFilter} onValueChange={handleFilterChange}>
          <SelectTrigger aria-label="Filter runs by status" className="w-[110px] h-7 text-xs">
            <SelectValue placeholder="Filter" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="all" className="text-xs">All</SelectItem>
            <SelectItem value="succeeded" className="text-xs">Succeeded</SelectItem>
            <SelectItem value="failed" className="text-xs">Failed</SelectItem>
            <SelectItem value="running" className="text-xs">Running</SelectItem>
            <SelectItem value="pending" className="text-xs">Pending</SelectItem>
            <SelectItem value="cancelled" className="text-xs">Cancelled</SelectItem>
          </SelectContent>
        </Select>
      </div>

      {/* Run List */}
      <ScrollArea className="flex-1">
        <div className="p-3 space-y-2">
          {loading ? (
            <div className="flex items-center justify-center py-8">
              <Loader2 size={14} strokeWidth={1.5} className="animate-spin text-muted-foreground" />
            </div>
          ) : runs.length === 0 ? (
            <div className="flex flex-col items-center justify-center py-10 text-muted-foreground">
              <Clock className="h-6 w-6 mb-2 opacity-30" />
              <span className="text-xs">No runs found</span>
            </div>
          ) : (
            <>
              {runs.map((run) => (
                <RunListItem
                  key={run.id}
                  run={run}
                  canRetry={canEdit}
                  onRetry={handleRetry}
                  isRetrying={retrying === run.id}
                />
              ))}
            </>
          )}
        </div>
      </ScrollArea>

      {/* Pagination */}
      {(hasNextPage || hasPrevPage) && (
        <div className="px-4 py-2 border-t border-fill-2 flex items-center justify-between shrink-0">
          <Button
            variant="ghost"
            size="sm"
            onClick={() => setOffset(Math.max(0, offset - limit))}
            disabled={!hasPrevPage || loading}
            className="h-7 text-xs"
          >
            Previous
          </Button>
          <span className="text-xs text-muted-foreground">
            {offset + 1}-{Math.min(offset + limit, total)} of {total}
          </span>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => setOffset(offset + limit)}
            disabled={!hasNextPage || loading}
            className="h-7 text-xs"
          >
            Next
          </Button>
        </div>
      )}
    </div>
  )
}
