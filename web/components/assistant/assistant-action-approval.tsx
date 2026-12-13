'use client'

import { useEffect, useRef, type ReactNode } from 'react'
import { motion } from 'motion/react'
import { Loader2, Play, ShieldAlert } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { statusBadgeClass, statusBorderClass } from '@/lib/status-styles'
import type { YesNoRequest } from '@/lib/types/assistant'
import { ComposerProse } from '@/components/composer/ui'
import {
  ErrorBody,
  errorVariantFor,
  useHitlState,
} from '@/components/composer/composer-user-input-widget'

/**
 * Action-approval card (brief §5.2).
 *
 * Rendered for a `yes_no` HITL request whose `context.action ===
 * 'execute_integration_tool'` — i.e. the agent wants to run a write/destructive
 * integration action. Reads/writes the chat store through the shared HITL hook,
 * so the Run/Cancel answer flows through the same resume path as every other
 * widget. Read-shaped actions never reach this card (they run instantly).
 */
interface Props {
  request: YesNoRequest
  answered: boolean
}

export function AssistantActionApproval({ request, answered }: Props) {
  const ctx = (request.context ?? {}) as Record<string, unknown>
  const integration =
    typeof ctx.integration_name === 'string' ? ctx.integration_name : 'integration'
  const tool = typeof ctx.tool_name === 'string' ? ctx.tool_name : 'action'
  const qualified = `${integration}.${tool}`

  const { submittingUserInput, error, isActive, submit, clearError } = useHitlState(
    request.request_id
  )

  const runRef = useRef<HTMLButtonElement | null>(null)
  useEffect(() => {
    if (isActive && !answered && !error) runRef.current?.focus()
  }, [isActive, answered, error])

  if (answered) {
    return <ActionShell qualified={qualified} message={request.message} dim />
  }

  if (error) {
    const variant = errorVariantFor(error.status)
    return (
      <ActionShell qualified={qualified} message={request.message} accent>
        <ErrorBody
          status={error.status}
          message={error.message}
          onRetry={variant.retryable ? () => clearError() : undefined}
        />
      </ActionShell>
    )
  }

  const onRun = async () => {
    if (submittingUserInput) return
    await submit({ kind: 'yes_no', answer: true })
  }
  const onCancel = async () => {
    if (submittingUserInput) return
    await submit({ kind: 'yes_no', answer: false })
  }

  return (
    <motion.div
      initial={{ opacity: 0, y: 4 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.15 }}
      className="min-w-0 max-w-full"
    >
      <ActionShell qualified={qualified} message={request.message}>
        <div
          role="group"
          aria-label={`Approve running ${qualified}`}
          className="flex flex-wrap items-center justify-end gap-x-2 gap-y-1 pt-0.5 min-w-0"
        >
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={onCancel}
            disabled={submittingUserInput}
            className="h-6 px-2.5 text-xs"
          >
            Cancel
          </Button>
          <Button
            ref={runRef}
            type="button"
            variant="default"
            size="sm"
            onClick={onRun}
            disabled={submittingUserInput}
            className="h-6 px-2.5 text-xs gap-1"
          >
            {submittingUserInput ? (
              <>
                <Loader2
                  size={11}
                  strokeWidth={1.5}
                  className="motion-safe:animate-spin flex-shrink-0"
                  aria-hidden="true"
                />
                <span>Running…</span>
              </>
            ) : (
              <>
                <Play size={11} strokeWidth={1.75} className="flex-shrink-0" aria-hidden="true" />
                Run
              </>
            )}
          </Button>
        </div>
      </ActionShell>
    </motion.div>
  )
}

function ActionShell({
  qualified,
  message,
  children,
  dim,
  accent,
}: {
  qualified: string
  message: string
  children?: ReactNode
  dim?: boolean
  accent?: boolean
}) {
  return (
    <div
      role="region"
      aria-label={`Run ${qualified}?`}
      data-assistant-action-approval=""
      className={cn(
        'rounded-lg border bg-(--field-section-bg) text-card-foreground overflow-hidden min-w-0 max-w-full',
        accent ? 'border-destructive/40' : statusBorderClass.pending,
        dim && 'opacity-60'
      )}
    >
      <div className="px-2.5 py-2 space-y-1.5 min-w-0">
        <div className="flex items-start gap-1.5 min-w-0">
          <span
            aria-hidden="true"
            className={cn(
              'mt-0.5 flex-shrink-0 inline-flex h-5 w-5 items-center justify-center rounded-md',
              statusBadgeClass.pending
            )}
          >
            <ShieldAlert size={12} strokeWidth={1.75} />
          </span>
          <div className="min-w-0">
            <div className="text-xs font-medium wrap-break-word wrap-anywhere">
              Run <span className="font-mono text-xs">{qualified}</span>?
            </div>
            <div className="text-xs text-muted-foreground">
              {dim ? 'Reviewed.' : 'This action makes changes — approve to run it.'}
            </div>
          </div>
        </div>

        {message && (
          <div className="pl-[26px] min-w-0">
            <ComposerProse tone={dim ? 'muted' : 'default'}>{message}</ComposerProse>
          </div>
        )}

        {!dim && children}
      </div>
    </div>
  )
}

export default AssistantActionApproval
