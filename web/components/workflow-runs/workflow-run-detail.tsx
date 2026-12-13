'use client'

import { useState, useEffect, useCallback, useRef } from 'react'
import {
  ArrowLeft,
  Loader2,
  AlertTriangle,
  FileInput,
  FileOutput,
  Scissors,
  ChevronDown,
  Copy,
} from 'lucide-react'
import { toast } from 'sonner'
import { cn } from '@/lib/utils'
import { Button } from '@/components/ui/button'
import { ScrollArea } from '@/components/ui/scroll-area'
import { workflowRunsAPI } from '@/lib/api/workflow-runs'
import { isTruncatedOutput, type WorkflowRunDetail } from '@/types/workflow-runs'
import {
  WorkflowRunStatusBadge,
  WorkflowRunAdHocBadge,
  getRunStatusMeta,
  getTriggerMeta,
  formatRunDuration,
  formatRelativeTime,
  formatAbsoluteTime,
} from './run-status'
import { RunOutputView, ReadableValue } from './run-output-view'

interface WorkflowRunDetailViewProps {
  runId: string
  onBack: () => void
  // Canvas output deep-link: expand + scroll the Output step into view.
  focusOutput?: boolean
  focusSeq?: number
}

// Reference field inside a timeline detail card. IDs opt into mono; prose
// values (timestamps, durations, trigger) stay Inter per the run-timeline mock.
function Field({ label, mono, children }: { label: string; mono?: boolean; children: React.ReactNode }) {
  return (
    <div className="space-y-0.5">
      <p className="text-2xs uppercase tracking-wider text-(--peek-muted)">{label}</p>
      <div className={cn('text-xs break-all text-(--run-body-fg)', mono && 'font-mono tabular-nums')}>
        {children}
      </div>
    </div>
  )
}

// One timeline step: a status/icon circle over the shared dashed rail, and a
// single card — 40px header row (title + timestamp + chevron) with the
// expandable detail region inside the same card below a hairline divider.
function TimelineStep({
  circle,
  title,
  meta,
  open,
  onToggle,
  containerRef,
  children,
}: {
  circle: React.ReactNode
  title: React.ReactNode
  meta?: React.ReactNode
  open: boolean
  onToggle: () => void
  containerRef?: React.Ref<HTMLDivElement>
  children?: React.ReactNode
}) {
  return (
    <div ref={containerRef} className="flex gap-2">
      {/* relative → paints above the absolutely-positioned rail behind it */}
      <div className="relative flex w-6 shrink-0 justify-center pt-2">{circle}</div>
      <div className="min-w-0 flex-1 overflow-hidden rounded-lg border border-(--run-card-border) bg-(--run-card-bg)">
        <button
          type="button"
          onClick={onToggle}
          aria-expanded={open}
          className="flex h-10 min-h-10 w-full cursor-pointer items-center justify-between gap-2 px-3 text-left transition-colors hover:bg-(--panel-row-hover) focus-visible:bg-(--panel-row-hover)"
        >
          <span className="truncate text-sm font-medium text-foreground">{title}</span>
          <span className="flex shrink-0 items-center gap-2 text-xs font-normal text-(--peek-muted)">
            {/* Timestamps here are Inter, not mono — approved run-timeline mock
                deviation from the mono-usage rule; run/step IDs stay mono. */}
            {meta && <span>{meta}</span>}
            <ChevronDown
              size={14}
              strokeWidth={1.5}
              aria-hidden="true"
              className={cn('transition-transform', open && 'rotate-180')}
            />
          </span>
        </button>
        {open && children && (
          <div className="border-t border-(--run-card-divider) bg-(--run-card-detail-bg) px-3 pt-[13px] pb-3 text-xs leading-[17.4px] text-(--run-body-fg)">
            {children}
          </div>
        )}
      </div>
    </div>
  )
}

// Rail circles (24px): neutral ring + 12px status dot for lifecycle steps;
// filled circles for input (blue) / output (ink) / error (danger).
function DotCircle({ dotClass }: { dotClass: string }) {
  return (
    <span className="flex size-6 items-center justify-center rounded-full border border-(--run-circle-border) bg-(--run-circle-bg)">
      <span className={cn('size-3 rounded-full', dotClass)} aria-hidden="true" />
    </span>
  )
}

function IconCircle({
  icon: Icon,
  className,
}: {
  icon: React.ElementType
  className?: string
}) {
  return (
    <span className={cn('flex size-6 items-center justify-center rounded-full', className)}>
      <Icon size={14} strokeWidth={1.5} aria-hidden="true" />
    </span>
  )
}

export function WorkflowRunDetailView({ runId, onBack, focusOutput, focusSeq }: WorkflowRunDetailViewProps) {
  const [run, setRun] = useState<WorkflowRunDetail | null>(null)
  const [loading, setLoading] = useState(true)
  const [timingOpen, setTimingOpen] = useState(false)
  const [inputOpen, setInputOpen] = useState(false)
  const [outputOpen, setOutputOpen] = useState(true)
  const [errorOpen, setErrorOpen] = useState(true)
  const outputStepRef = useRef<HTMLDivElement>(null)

  // Re-open the Output step when a new deep-link focus arrives (render-phase
  // adjustment; the scroll itself happens in the effect below once data is in).
  const [appliedFocusSeq, setAppliedFocusSeq] = useState<number | undefined>(undefined)
  if (focusOutput && focusSeq !== appliedFocusSeq) {
    setAppliedFocusSeq(focusSeq)
    if (!outputOpen) setOutputOpen(true)
  }

  const fetchRun = useCallback(async () => {
    setLoading(true)
    try {
      const detail = await workflowRunsAPI.getWorkflowRun(runId)
      setRun(detail)
    } catch (error: any) {
      toast.error('Failed to load run', { description: error?.message })
    } finally {
      setLoading(false)
    }
  }, [runId])

  useEffect(() => {
    fetchRun()
  }, [fetchRun])

  // A deep-link can land here while the run is still executing, showing a
  // snapshot with no Output step. Poll until the run reaches a terminal
  // status so the Output/Error steps appear without a back-and-reopen; the
  // interval stops on its own once the fetched status is terminal. Refreshes
  // bypass `loading` so the timeline doesn't flash a spinner every tick.
  const isLive = run?.status === 'running' || run?.status === 'pending'
  useEffect(() => {
    if (!isLive) return
    let disposed = false
    const id = setInterval(async () => {
      try {
        const detail = await workflowRunsAPI.getWorkflowRun(runId)
        if (!disposed) setRun(detail)
      } catch {
        // Transient poll failure — keep the current snapshot; next tick retries.
      }
    }, 4000)
    return () => {
      disposed = true
      clearInterval(id)
    }
  }, [isLive, runId])

  useEffect(() => {
    if (!focusOutput || loading || !run) return
    const el = outputStepRef.current
    if (!el) return
    const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches
    el.scrollIntoView({ behavior: reduceMotion ? 'auto' : 'smooth', block: 'start' })
  }, [focusOutput, focusSeq, loading, run])

  const output = run?.output_summary ?? null
  const truncated = output && isTruncatedOutput(output) ? output : null
  const finalNode =
    output && typeof output === 'object' && !Array.isArray(output) && 'final_node' in output
      ? String((output as Record<string, unknown>).final_node)
      : null

  const copyRunId = () => {
    if (!run) return
    try {
      navigator.clipboard?.writeText(run.run_id)
      toast.success('Run id copied')
    } catch {}
  }

  const steps: React.ReactNode[] = []
  if (run) {
    const statusMeta = getRunStatusMeta(run.status)
    const triggerMeta = getTriggerMeta(run.trigger_type)
    const TriggerIcon = triggerMeta.icon
    const hasInput = run.input_snapshot !== null
    const hasOutput = output !== null
    const hasError = !!run.error_message

    // Start-step dot: mock defines success/neutral dot tokens; live states
    // (running/failed/paused/pending) keep their status-ramp hue.
    const startDotClass =
      run.status === 'succeeded'
        ? 'bg-(--run-dot-success)'
        : run.status === 'cancelled' || run.status === 'skipped'
          ? 'bg-(--run-dot-neutral)'
          : statusMeta.dotColor

    steps.push(
      <TimelineStep
        key="start"
        circle={<DotCircle dotClass={startDotClass} />}
        title="Run started"
        meta={formatRelativeTime(run.started_at ?? run.created_at)}
        open={timingOpen}
        onToggle={() => setTimingOpen((o) => !o)}
      >
        <div className="grid grid-cols-2 gap-x-4 gap-y-3">
          <Field label="Started">{formatAbsoluteTime(run.started_at)}</Field>
          <Field label="Completed">{formatAbsoluteTime(run.completed_at)}</Field>
          <Field label="Duration">{formatRunDuration(run.duration_seconds)}</Field>
          <Field label="Trigger">
            <span className="inline-flex items-center gap-1">
              <TriggerIcon size={11} strokeWidth={1.5} aria-hidden="true" />
              {triggerMeta.label}
            </span>
          </Field>
          {run.deployment_id && <Field label="Deployment" mono>{run.deployment_id}</Field>}
          {run.schedule_id && <Field label="Schedule" mono>{run.schedule_id}</Field>}
          {run.api_key_id && <Field label="API key" mono>{run.api_key_id}</Field>}
        </div>
      </TimelineStep>
    )

    if (hasInput) {
      steps.push(
        <TimelineStep
          key="input"
          circle={<IconCircle icon={FileInput} className="bg-(--accent-blue) text-white" />}
          title="Input"
          open={inputOpen}
          onToggle={() => setInputOpen((o) => !o)}
        >
          <div className="overflow-x-auto">
            <ReadableValue value={run.input_snapshot} />
          </div>
        </TimelineStep>
      )
    }

    if (hasOutput) {
      steps.push(
        <TimelineStep
          key="output"
          containerRef={outputStepRef}
          circle={<IconCircle icon={FileOutput} className="bg-(--ink-solid) text-white" />}
          title={
            finalNode ? (
              <>
                Output <span className="font-mono text-xs text-(--peek-muted)">· {finalNode}</span>
              </>
            ) : (
              'Output'
            )
          }
          open={outputOpen}
          onToggle={() => setOutputOpen((o) => !o)}
        >
          {truncated ? (
            <div className="space-y-1.5">
              <div className="flex items-center gap-1.5 text-xs text-(--status-warning-1)">
                <Scissors size={14} strokeWidth={1.5} aria-hidden="true" />
                <span>
                  Output too large to store (
                  <span className="font-mono tabular-nums">{truncated.original_size}</span> bytes)
                </span>
              </div>
              {truncated.kept_keys.length > 0 && (
                <p className="text-xs text-muted-foreground">
                  Kept keys:{' '}
                  <span className="font-mono break-all">{truncated.kept_keys.join(', ')}</span>
                </p>
              )}
            </div>
          ) : (
            <RunOutputView output={output} />
          )}
        </TimelineStep>
      )
    }

    if (hasError) {
      steps.push(
        <TimelineStep
          key="error"
          circle={<IconCircle icon={AlertTriangle} className="bg-(--status-danger-1) text-white" />}
          title="Error"
          open={errorOpen}
          onToggle={() => setErrorOpen((o) => !o)}
        >
          <div className="rounded-md border border-(--status-danger-br) bg-(--status-danger-0) p-2.5 text-xs text-(--status-danger-1) whitespace-pre-wrap break-words">
            {run.error_message}
          </div>
        </TimelineStep>
      )
    }
  }

  return (
    <div className="flex flex-col h-full">
      {/* Header — "Run details [Success]" row above the timeline */}
      <div className="px-5 py-3 border-b border-(--peek-divider) flex items-center gap-2.5 shrink-0">
        <Button
          type="button"
          variant="ghost"
          size="icon"
          aria-label="Back to run history"
          onClick={onBack}
          className="h-7 w-7 shrink-0"
        >
          <ArrowLeft size={14} strokeWidth={1.5} aria-hidden="true" />
        </Button>
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2">
            <h3 className="text-sm font-medium text-foreground">Run details</h3>
            {run && <WorkflowRunStatusBadge status={run.status} />}
            {run?.is_ad_hoc && <WorkflowRunAdHocBadge />}
          </div>
          {run && (
            <button
              type="button"
              onClick={copyRunId}
              aria-label="Copy run id"
              title={run.run_id}
              className="group/id mt-0.5 flex items-center gap-1 max-w-full text-xs font-mono text-(--peek-muted) hover:text-foreground transition-colors"
            >
              <span className="truncate">{run.run_id}</span>
              <Copy
                size={12}
                strokeWidth={1.5}
                aria-hidden="true"
                className="shrink-0 opacity-0 group-hover/id:opacity-60 transition-opacity"
              />
            </button>
          )}
        </div>
      </div>

      {/* Radix's viewport inner wrapper is inline-styled display:table (min-content
          sizing), so a wide output leaf widens the whole timeline column past the
          panel edge — force it back to block/min-w-0 so the Readable view wraps and
          fits. Same neutralizer the node inspector's ScrollArea uses. */}
      <ScrollArea className="flex-1 [&_[data-radix-scroll-area-viewport]>div]:block! [&_[data-radix-scroll-area-viewport]>div]:min-w-0! [&_[data-radix-scroll-area-viewport]>div]:max-w-full!">
        {loading ? (
          <div className="flex items-center justify-center py-10">
            <Loader2 size={14} strokeWidth={1.5} className="motion-safe:animate-spin text-muted-foreground" />
          </div>
        ) : !run ? (
          <div className="flex flex-col items-center justify-center py-10 text-muted-foreground">
            <AlertTriangle size={14} strokeWidth={1.5} className="mb-2 opacity-50" />
            <span className="text-xs">Run not found</span>
          </div>
        ) : (
          <div className="px-5 pt-4 pb-5">
            <div className="relative">
              {/* Continuous dashed rail, centered under the 24px circles;
                  starts 12px below the top, stops 16px above the last card. */}
              <span
                aria-hidden="true"
                className="absolute left-[11.5px] top-3 bottom-4 w-px border-l border-dashed border-(--timeline-rail)"
              />
              <div className="space-y-3">{steps}</div>
            </div>
          </div>
        )}
      </ScrollArea>
    </div>
  )
}
