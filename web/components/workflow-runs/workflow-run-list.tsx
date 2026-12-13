'use client'

import { useState, useEffect } from 'react'
import { useQuery, useQueryClient, keepPreviousData } from '@tanstack/react-query'
import { motion, AnimatePresence } from 'motion/react'
import { Loader2, History, ChevronRight, AlertTriangle, FlaskConical } from 'lucide-react'
import { cn } from '@/lib/utils'
import { Button } from '@/components/ui/button'
import { ScrollArea } from '@/components/ui/scroll-area'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { workflowRunsAPI } from '@/lib/api/workflow-runs'
import type { WorkflowRunListItem, WorkflowRunStatus } from '@/types/workflow-runs'
import {
  WorkflowRunStatusDot,
  getTriggerMeta,
  formatRunDuration,
  formatRelativeTime,
  formatAbsoluteTime,
} from './run-status'
import { WorkflowRunDetailView } from './workflow-run-detail'

// Canvas → Runs deep-link: a node's output chip was clicked. runId is the live
// executor run id (null when unknown); seq makes repeated clicks re-fire.
export interface RunsOutputDeepLink {
  nodeId: string
  runId: string | null
  seq: number
}

// Already-applied deep-links. Module scope on purpose: this list remounts on
// every Runs-tab revisit (and panel remount), and per-instance state would
// re-run a stale one-shot deep-link. Identity-keyed; marked once the fetch
// settles (success, failure, or cancellation) so a failed first fetch can't
// leave the link armed to re-fire into another workflow later.
let consumedOutputDeepLink: RunsOutputDeepLink | null = null

interface WorkflowRunListProps {
  workflowId: string
  outputDeepLink?: RunsOutputDeepLink | null
}

const STATUS_FILTERS: { value: WorkflowRunStatus | 'all'; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'succeeded', label: 'Succeeded' },
  { value: 'failed', label: 'Failed' },
  { value: 'running', label: 'Running' },
  { value: 'interrupted', label: 'Paused' },
  { value: 'pending', label: 'Pending' },
  { value: 'cancelled', label: 'Cancelled' },
  { value: 'skipped', label: 'Skipped' },
]

// Live-ticking elapsed for a running row ("running 0:42"). Interval runs only
// while active; cleared on unmount / when the run leaves the running state.
function useElapsed(startedAt: string | null, active: boolean): string | null {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!active || !startedAt) return
    const id = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(id)
  }, [active, startedAt])
  if (!active || !startedAt) return null
  const secs = Math.max(0, Math.floor((now - new Date(startedAt).getTime()) / 1000))
  return `${Math.floor(secs / 60)}:${String(secs % 60).padStart(2, '0')}`
}

// One run row as a 42px card (same card language as the detail timeline):
// status dot lead, time headline (live-ticking while running), short run id,
// inline first error line on failures; duration / test-run / trigger glyph
// trail right.
function RunRow({ run, onSelect }: { run: WorkflowRunListItem; onSelect: (id: string) => void }) {
  const isRunning = run.status === 'running'
  const isFailed = run.status === 'failed'
  const elapsed = useElapsed(run.started_at, isRunning)
  const triggerMeta = getTriggerMeta(run.trigger_type)
  const TriggerIcon = triggerMeta.icon

  return (
    <motion.button
      type="button"
      initial={{ opacity: 0, y: 3 }}
      animate={{ opacity: 1, y: 0 }}
      onClick={() => onSelect(run.id)}
      className={cn(
        'group flex h-[42px] w-full cursor-pointer items-center gap-2.5 px-3 text-left',
        'rounded-lg border border-(--run-card-border) bg-(--run-card-bg) transition-colors',
        'hover:bg-(--panel-row-hover) focus-visible:bg-(--panel-row-hover)'
      )}
    >
      <WorkflowRunStatusDot status={run.status} className="shrink-0" />

      <span
        className={cn(
          'shrink-0 text-xs font-medium tabular-nums',
          isRunning ? 'text-(--status-info-1)' : 'text-foreground'
        )}
        title={formatAbsoluteTime(run.started_at ?? run.created_at)}
      >
        {isRunning && elapsed ? `running ${elapsed}` : formatRelativeTime(run.started_at ?? run.created_at)}
      </span>

      {/* Short run id — per-row identity (full id on hover; click opens detail) */}
      <span className="shrink-0 font-mono text-xs text-(--peek-muted)" title={run.run_id}>
        {run.run_id.slice(0, 8)}
      </span>

      {isFailed && run.error_message && (
        <span className="min-w-0 truncate text-xs text-(--status-danger-1)" title={run.error_message}>
          {run.error_message}
        </span>
      )}

      <span className="ml-auto flex shrink-0 items-center gap-2 text-(--peek-muted)">
        <span className="text-xs tabular-nums">{formatRunDuration(run.duration_seconds)}</span>
        {run.is_ad_hoc && <FlaskConical size={12} strokeWidth={1.5} aria-label="Test run" className="opacity-70" />}
        <span aria-label={triggerMeta.label} title={triggerMeta.label} className="inline-flex">
          <TriggerIcon size={12} strokeWidth={1.5} aria-hidden="true" />
        </span>
        <ChevronRight
          size={12}
          strokeWidth={1.5}
          aria-hidden="true"
          className="opacity-0 -translate-x-1 transition-all group-hover:opacity-60 group-hover:translate-x-0"
        />
      </span>
    </motion.button>
  )
}

const RUNS_PAGE_LIMIT = 20

// Shared query config — used by the list below AND by hover-prefetch on the
// Runs tab trigger (workflow-right-panel.tsx). Same key → the prefetched page
// is served from cache when the panel mounts. The BE list is sub-ms and
// staleTime is 5min (query-provider), so repeat opens are instant.
export function workflowRunsListQuery(
  workflowId: string,
  status: WorkflowRunStatus | 'all',
  offset: number
) {
  return {
    queryKey: ['workflow-runs', workflowId, status, offset] as const,
    queryFn: () =>
      workflowRunsAPI.getWorkflowRuns({
        workflow_id: workflowId,
        status: status === 'all' ? undefined : status,
        limit: RUNS_PAGE_LIMIT,
        offset,
      }),
  }
}

function RunListView({ workflowId, onSelectRun }: { workflowId: string; onSelectRun: (id: string) => void }) {
  const [statusFilter, setStatusFilter] = useState<WorkflowRunStatus | 'all'>('all')
  const [offset, setOffset] = useState(0)

  const { data, isLoading, isError, isFetching } = useQuery({
    ...workflowRunsListQuery(workflowId, statusFilter, offset),
    // Keep the current page on screen while the next/filtered page loads.
    placeholderData: keepPreviousData,
    // Stale-while-revalidate: show cached rows instantly on tab open, but always
    // revalidate (the BE list is sub-ms) so a just-completed run appears. The
    // global default is refetchOnMount:false, which would otherwise show stale.
    refetchOnMount: 'always',
  })

  // Server returns newest-first by created_at — render as-is, do not re-sort.
  const runs = data?.runs ?? []
  const hasNextPage = data?.has_more ?? false
  const hasPrevPage = offset > 0

  const handleFilterChange = (value: string) => {
    setStatusFilter(value as WorkflowRunStatus | 'all')
    setOffset(0)
  }

  return (
    <div className="flex flex-col h-full">
      {/* Header + filter */}
      <div className="px-5 py-2 border-b border-(--peek-divider) flex items-center justify-between shrink-0">
        <div className="flex items-center gap-2">
          <History size={14} strokeWidth={1.5} className="text-(--peek-muted)" aria-hidden="true" />
          <span className="text-xs text-(--peek-muted) uppercase tracking-wider">Run history</span>
        </div>
        <Select value={statusFilter} onValueChange={handleFilterChange}>
          <SelectTrigger className="w-[110px] h-7 text-xs">
            <SelectValue placeholder="Filter" />
          </SelectTrigger>
          <SelectContent>
            {STATUS_FILTERS.map((f) => (
              <SelectItem key={f.value} value={f.value} className="text-xs">
                {f.label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      {/* Run list — one card per run */}
      <ScrollArea className="flex-1">
        {isLoading ? (
          <div className="flex items-center justify-center py-8">
            <Loader2 size={14} strokeWidth={1.5} className="motion-safe:animate-spin text-muted-foreground" />
          </div>
        ) : isError ? (
          <div className="flex flex-col items-center justify-center py-10 text-muted-foreground">
            <AlertTriangle size={14} strokeWidth={1.5} className="mb-2 opacity-50" aria-hidden="true" />
            <span className="text-xs">Couldn’t load run history</span>
          </div>
        ) : runs.length === 0 ? (
          <div className="flex flex-col items-center justify-center py-10 text-muted-foreground">
            <History size={14} strokeWidth={1.5} className="mb-2 opacity-40" aria-hidden="true" />
            <span className="text-xs">No runs found</span>
            <span className="text-xs text-muted-foreground mt-1">
              Runs of this workflow will appear here
            </span>
          </div>
        ) : (
          <div className="space-y-2 px-5 pt-4 pb-5">
            {runs.map((run) => (
              <RunRow key={run.id} run={run} onSelect={onSelectRun} />
            ))}
          </div>
        )}
      </ScrollArea>

      {/* Pagination — driven by has_more (BE dropped the total count) */}
      {(hasNextPage || hasPrevPage) && (
        <div className="px-5 py-2 border-t border-(--peek-divider) flex items-center justify-between shrink-0">
          <Button
            variant="ghost"
            size="sm"
            onClick={() => setOffset(Math.max(0, offset - RUNS_PAGE_LIMIT))}
            disabled={!hasPrevPage || isFetching}
            className="h-7 text-xs"
          >
            Previous
          </Button>
          <span className="text-xs font-mono text-(--peek-muted) tabular-nums">
            {offset + 1}–{offset + runs.length}
          </span>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => setOffset(offset + RUNS_PAGE_LIMIT)}
            disabled={!hasNextPage || isFetching}
            className="h-7 text-xs"
          >
            Next
          </Button>
        </div>
      )}
    </div>
  )
}

export function WorkflowRunList({ workflowId, outputDeepLink }: WorkflowRunListProps) {
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null)
  const [focus, setFocus] = useState<{ seq: number } | null>(null)
  const queryClient = useQueryClient()

  // Canvas output deep-link → drill into the matching run and focus its Output
  // step. The run detail payload is run-level, so "the clicked node's step" maps
  // onto the single Output step (final_node is shown in its title).
  useEffect(() => {
    if (!outputDeepLink || outputDeepLink === consumedOutputDeepLink) return
    if (!workflowId || workflowId === 'new') return
    let cancelled = false
    // Force-fresh first page: the just-finished run isn't in the 5min-stale cache.
    queryClient
      .fetchQuery({ ...workflowRunsListQuery(workflowId, 'all', 0), staleTime: 0 })
      .then((data) => {
        if (cancelled || outputDeepLink === consumedOutputDeepLink) return
        if (data.runs.length === 0) return
        // Map the live executor run id onto history; if the run isn't ingested
        // yet, fall back to the newest run (server orders newest-first).
        const match = outputDeepLink.runId
          ? data.runs.find((r) => r.run_id === outputDeepLink.runId)
          : undefined
        setSelectedRunId((match ?? data.runs[0]).id)
        setFocus({ seq: outputDeepLink.seq })
      })
      .catch(() => {
        // List view renders its own error state; the deep-link just degrades.
      })
      .finally(() => {
        // Consume regardless of outcome — a rejected or cancelled first fetch
        // must not leave the one-shot link armed to re-fire later (possibly
        // into a different workflow's list).
        consumedOutputDeepLink = outputDeepLink
      })
    return () => {
      cancelled = true
    }
  }, [outputDeepLink, workflowId, queryClient])

  // A brand-new, unsaved workflow has no run history yet.
  if (!workflowId || workflowId === 'new') {
    return (
      <div className="flex flex-col items-center justify-center h-full text-muted-foreground px-6 text-center">
        <History size={14} strokeWidth={1.5} className="mb-2 opacity-40" aria-hidden="true" />
        <span className="text-xs">No run history yet</span>
        <span className="text-xs text-muted-foreground mt-1">
          Save and run this workflow to see its history
        </span>
      </div>
    )
  }

  return (
    <AnimatePresence mode="wait">
      <motion.div
        key={selectedRunId ?? 'list'}
        initial={{ opacity: 0, x: selectedRunId ? 10 : -10 }}
        animate={{ opacity: 1, x: 0 }}
        exit={{ opacity: 0, x: selectedRunId ? -10 : 10 }}
        transition={{ duration: 0.15 }}
        className="h-full"
      >
        {selectedRunId ? (
          <WorkflowRunDetailView
            runId={selectedRunId}
            onBack={() => {
              setSelectedRunId(null)
              setFocus(null)
            }}
            focusOutput={!!focus}
            focusSeq={focus?.seq}
          />
        ) : (
          <RunListView
            workflowId={workflowId}
            onSelectRun={(id) => {
              // Manual drill-in — don't inherit a previous deep-link's focus.
              setFocus(null)
              setSelectedRunId(id)
            }}
          />
        )}
      </motion.div>
    </AnimatePresence>
  )
}
