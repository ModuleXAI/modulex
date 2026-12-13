// Modified for the self-hosted version of ModuleX.
'use client'

import { useMemo, useState } from 'react'
import type { Node as FlowNode } from '@xyflow/react'
import {
  AlertCircle,
  ChevronDown,
  Copy,
  CheckCircle2,
  XCircle,
  Sparkles,
} from 'lucide-react'
import {
  Dialog,
  DialogContent,
  DialogTitle,
  DialogDescription,
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import {
  Collapsible,
  CollapsibleContent,
  CollapsibleTrigger,
} from '@/components/ui/collapsible'
import { cn } from '@/lib/utils'
import { statusDotClass, statusTextClass } from '@/lib/status-styles'
import { filesErrorCopy } from '@/lib/workflow/files-node'
import type { ErrorDialogData } from '@/hooks/use-workflow-execution'

interface WorkflowRunErrorDialogProps {
  data: ErrorDialogData
  onOpenChange: (open: boolean) => void
  onFixWithComposer: () => void
  /** Resolves failed-node ids to their human labels for the summary + log. */
  nodes: FlowNode[]
  isMobile?: boolean
}

// Per-event-type presentation for the execution-log step list, mapped onto the
// semantic status ramp: started→processing, completed/done→success,
// retry/pause→pending, error→error, muted for the rest.
const EVENT_META: Record<string, { label: string; dot: string; text: string }> = {
  node_started: { label: 'Started', dot: statusDotClass.processing, text: 'text-muted-foreground' },
  node_update: { label: 'Completed', dot: statusDotClass.success, text: 'text-muted-foreground' },
  node_end: { label: 'Completed', dot: statusDotClass.success, text: 'text-muted-foreground' },
  node_retry: { label: 'Retrying', dot: statusDotClass.pending, text: statusTextClass.pending },
  node_error: { label: 'Errored', dot: statusDotClass.error, text: statusTextClass.error },
  error: { label: 'Failed', dot: statusDotClass.error, text: statusTextClass.error },
  interrupt: { label: 'Paused', dot: statusDotClass.pending, text: statusTextClass.pending },
  done: { label: 'Done', dot: statusDotClass.success, text: 'text-muted-foreground' },
  end: { label: 'Done', dot: statusDotClass.success, text: 'text-muted-foreground' },
}

function eventMeta(type: string) {
  return EVENT_META[type] ?? { label: type, dot: 'bg-muted-foreground/40', text: 'text-muted-foreground' }
}

const MAX_LOG_STEPS = 8

export function WorkflowRunErrorDialog({
  data,
  onOpenChange,
  onFixWithComposer,
  nodes,
  isMobile = false,
}: WorkflowRunErrorDialogProps) {
  const [errorOpen, setErrorOpen] = useState(true)
  const [copied, setCopied] = useState(false)

  // id → human label, so prose reads the node's name while the raw id stays a
  // mono technical token.
  const nodeLabelById = useMemo(() => {
    const map = new Map<string, string>()
    for (const node of nodes) {
      const label = typeof node.data?.label === 'string' ? node.data.label : undefined
      if (label) map.set(node.id, label)
    }
    return map
  }, [nodes])

  const resolveLabel = (nodeRef?: string) =>
    nodeRef ? nodeLabelById.get(nodeRef) ?? nodeRef : undefined

  const failedNodeLabel = resolveLabel(data.errorNode)
  const summary = failedNodeLabel
    ? `The ${failedNodeLabel} node failed during execution.`
    : 'An error occurred during this run.'

  // A recognized error code carries actionable copy; the raw backend prose
  // stays available below it rather than being the only thing on screen.
  const guidance = filesErrorCopy(data.errorCode)

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(data.error)
      setCopied(true)
      setTimeout(() => setCopied(false), 1800)
    } catch {
      // clipboard unavailable — nothing to recover
    }
  }

  const shownEvents = data.sseEvents.slice(-MAX_LOG_STEPS)
  const hiddenSteps = data.sseEvents.length - shownEvents.length

  return (
    <Dialog open={data.show} onOpenChange={onOpenChange}>
      <DialogContent
        className={cn('gap-0 p-0 overflow-hidden', isMobile ? 'max-w-[95vw]' : 'max-w-[460px]')}
      >
        {/* Header */}
        <div
          className={cn(
            'flex items-start border-b border-fill-2',
            isMobile ? 'gap-2.5 px-4 py-3.5' : 'gap-3 px-5 py-4'
          )}
        >
          <div
            className={cn(
              'rounded-xl bg-(--status-danger-0) flex items-center justify-center shrink-0',
              isMobile ? 'w-8 h-8' : 'w-9 h-9'
            )}
          >
            <AlertCircle size={isMobile ? 16 : 18} strokeWidth={1.5} className="text-(--status-danger-1)" aria-hidden />
          </div>
          <div className="min-w-0 pt-0.5">
            <DialogTitle className={cn('font-semibold leading-tight', isMobile ? 'text-sm' : 'text-base')}>
              Run failed
            </DialogTitle>
            <DialogDescription className="text-xs text-muted-foreground mt-1 leading-relaxed">
              {summary}
            </DialogDescription>
          </div>
        </div>

        {/* Body */}
        <div className={cn('space-y-3.5', isMobile ? 'px-4 py-3.5' : 'px-5 py-4')}>
          {guidance && (
            <div className="rounded-lg border border-fill-2 bg-fill-3 px-3 py-2.5">
              <p className="text-xs leading-relaxed text-foreground">{guidance}</p>
            </div>
          )}

          {/* Error message — collapsible code block */}
          <Collapsible open={errorOpen} onOpenChange={setErrorOpen}>
            <div className="rounded-lg border border-(--status-danger-br) bg-(--status-danger-0) overflow-hidden">
              <div className="flex items-center justify-between gap-2 px-3 py-2">
                <CollapsibleTrigger className="group flex items-center gap-1.5 min-w-0 text-left focus:outline-hidden">
                  <ChevronDown
                    size={14}
                    strokeWidth={1.5}
                    aria-hidden
                    className="shrink-0 text-(--status-danger-1)/80 transition-transform duration-150 group-data-[state=closed]:-rotate-90"
                  />
                  <span className="text-[11px] font-medium uppercase tracking-wider text-(--status-danger-1)">
                    Error
                  </span>
                </CollapsibleTrigger>
                <button
                  type="button"
                  onClick={handleCopy}
                  aria-label="Copy error message"
                  className="surface-trigger inline-flex items-center gap-1 rounded-md px-1.5 py-1 text-[11px] text-muted-foreground"
                >
                  {copied ? (
                    <CheckCircle2 size={12} strokeWidth={1.5} className="text-(--status-success-1)" aria-hidden />
                  ) : (
                    <Copy size={12} strokeWidth={1.5} aria-hidden />
                  )}
                  {copied ? 'Copied' : 'Copy'}
                </button>
              </div>
              <CollapsibleContent className="data-[state=closed]:animate-collapse-up data-[state=open]:animate-collapse-down">
                <div className="px-3 pb-3">
                  <pre
                    className={cn(
                      'max-h-40 overflow-auto whitespace-pre-wrap break-words font-mono text-foreground/90',
                      isMobile ? 'text-[11px]' : 'text-xs'
                    )}
                    style={{ scrollbarWidth: 'thin', scrollbarColor: 'var(--border) transparent' }}
                  >
                    {data.error}
                  </pre>
                  {data.errorNode && (
                    <p className="mt-2 text-[10px] font-mono text-muted-foreground">
                      node <span className="text-foreground/70">{data.errorNode}</span>
                    </p>
                  )}
                </div>
              </CollapsibleContent>
            </div>
          </Collapsible>

          {/* Execution log — compact step list, failed node highlighted */}
          {data.sseEvents.length > 0 && (
            <div className="space-y-1.5">
              <span className="text-[10px] font-medium uppercase tracking-wider text-muted-foreground">
                Execution log
              </span>
              <div
                className={cn(
                  'rounded-lg border border-fill-2 bg-fill-3 overflow-y-auto',
                  isMobile ? 'max-h-28 p-2' : 'max-h-36 p-2.5'
                )}
                style={{ scrollbarWidth: 'thin', scrollbarColor: 'var(--border) transparent' }}
              >
                {hiddenSteps > 0 && (
                  <p className="px-1.5 pb-1 text-[10px] text-muted-foreground">
                    +{hiddenSteps} earlier step{hiddenSteps === 1 ? '' : 's'}
                  </p>
                )}
                <ol className="space-y-0.5">
                  {shownEvents.map((event, idx) => {
                    const meta = eventMeta(event.type)
                    const isFailed = event.type === 'node_error' || event.type === 'error'
                    const nodeLabel = resolveLabel(event.data?.node)
                    return (
                      <li
                        key={idx}
                        className={cn(
                          'flex items-center gap-2 rounded-md px-1.5 py-1',
                          isFailed && 'bg-(--status-danger-0)'
                        )}
                      >
                        {isFailed ? (
                          <XCircle size={13} strokeWidth={1.5} className="shrink-0 text-(--status-danger-1)" aria-hidden />
                        ) : (
                          <span className={cn('size-1.5 rounded-full shrink-0', meta.dot)} aria-hidden />
                        )}
                        <span className={cn('text-[11px] font-mono font-medium shrink-0', meta.text)}>
                          {meta.label}
                        </span>
                        {nodeLabel && (
                          <span
                            className={cn(
                              'text-[11px] truncate',
                              isFailed ? 'text-(--status-danger-1)/90' : 'text-foreground/70'
                            )}
                          >
                            {nodeLabel}
                          </span>
                        )}
                      </li>
                    )
                  })}
                </ol>
              </div>
            </div>
          )}

          {/* What "Fix with Composer" will do — sets expectations for the CTA. */}
          <p className="flex items-start gap-1.5 text-[11px] leading-relaxed text-muted-foreground/80">
            <Sparkles size={13} strokeWidth={1.5} className="mt-0.5 shrink-0 text-primary" aria-hidden />
            <span>Composer can read this run, diagnose the cause, fix the workflow, and re-test it.</span>
          </p>
        </div>

        {/* Footer */}
        <div
          className={cn(
            'flex items-center gap-2 border-t border-fill-2',
            data.runId ? 'justify-between' : 'justify-end',
            isMobile ? 'px-4 py-3' : 'px-5 py-3.5'
          )}
        >
          {data.runId && (
            <span
              className="hidden sm:inline-block max-w-[150px] truncate text-[10px] font-mono text-muted-foreground"
              title={data.runId}
            >
              run {data.runId}
            </span>
          )}
          <div className="flex items-center gap-2">
            <Button variant="outline" size="sm" className="h-8 text-xs" onClick={() => onOpenChange(false)}>
              Dismiss
            </Button>
            <Button size="sm" className="h-8 text-xs" onClick={onFixWithComposer}>
              <Sparkles size={14} strokeWidth={2} className="mr-1.5" aria-hidden />
              Fix with Composer
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  )
}
