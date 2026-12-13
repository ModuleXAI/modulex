'use client'

import { memo, useMemo } from 'react'
import { cn } from '@/lib/utils'
import type {
  ToolCallContentBlock,
  ToolResultContentBlock,
} from '@/lib/types/composer'
import {
  ComposerDataBlock,
  ComposerStatusBadge,
  ComposerToolCard,
  type ComposerStatusKind,
} from './ui'

interface ComposerInlineToolCallProps {
  toolCall: ToolCallContentBlock
  toolResult?: ToolResultContentBlock
  defaultOpen?: boolean
  /**
   * True when the run that produced this tool_call was interrupted by a HITL
   * pause before a tool_result could arrive. The renderer swaps the spinner
   * for a static "Interrupted" indicator so the row doesn't spin forever.
   */
  interrupted?: boolean
  /**
   * True when the user pressed Stop and the backend persisted this tool_call
   * with no tool_result (running_status 'cancelled'). Renders a static
   * "Stopped" indicator instead of spinning. Takes precedence over the live
   * running state; `interrupted` (HITL) still wins if both are set.
   */
  stopped?: boolean
}

// ----------------------------------------------------------------------------
// Helpers
// ----------------------------------------------------------------------------

function formatToolName(tool: string): string {
  // "add_node" → "add node". Keep lowercase to match the reference's quiet
  // technical tone; visual emphasis comes from typography weight, not casing.
  return tool.replace(/_/g, ' ')
}

function formatOutput(output: Record<string, unknown>): string {
  try {
    if (typeof output.content === 'string') {
      try {
        return JSON.stringify(JSON.parse(output.content), null, 2)
      } catch {
        return output.content
      }
    }
    return JSON.stringify(output, null, 2)
  } catch {
    return String(output)
  }
}

/**
 * Produce a short inline preview of the first input value — e.g. for
 * `add_node({ node_type: "webhook" })` we surface `node_type=webhook` so the
 * collapsed row already conveys what the tool is acting on.
 */
function inputPreview(input: Record<string, unknown>): string | null {
  const entries = Object.entries(input)
  if (entries.length === 0) return null
  const [k, v] = entries[0]
  const value =
    typeof v === 'string'
      ? v
      : v == null
        ? '∅'
        : typeof v === 'object'
          ? '{…}'
          : String(v)
  const trimmed = value.length > 64 ? `${value.slice(0, 61)}…` : value
  const more = entries.length > 1 ? `  +${entries.length - 1}` : ''
  return `${k}=${trimmed}${more}`
}

// ----------------------------------------------------------------------------
// Component
// ----------------------------------------------------------------------------

export const ComposerInlineToolCall = memo(function ComposerInlineToolCall({
  toolCall,
  toolResult,
  defaultOpen = false,
  interrupted = false,
  stopped = false,
}: ComposerInlineToolCallProps) {
  const isCompleted = !!toolResult
  const isError = toolResult?.output?.status === 'error'

  const status: ComposerStatusKind = useMemo(() => {
    if (interrupted && !isCompleted) return 'interrupted'
    if (stopped && !isCompleted) return 'cancelled'
    if (!isCompleted) return 'running'
    if (isError) return 'failed'
    return 'completed'
  }, [interrupted, stopped, isCompleted, isError])

  const summary = inputPreview(toolCall.input) ?? undefined
  const formattedInput = JSON.stringify(toolCall.input, null, 2)
  const formattedOutput = toolResult ? formatOutput(toolResult.output) : null

  // Only show the trailing badge when status is non-success — completed-success
  // is the most common case and a green dot is enough. 'cancelled' reads
  // "Stopped" (label only; the persisted status value stays 'cancelled').
  const trailing =
    status === 'completed' ? null : (
      <ComposerStatusBadge
        kind={status}
        label={status === 'cancelled' ? 'Stopped' : undefined}
        className="flex-shrink-0"
      />
    )

  return (
    <ComposerToolCard
      status={status}
      label={formatToolName(toolCall.tool)}
      summary={summary}
      trailing={trailing}
      defaultOpen={defaultOpen}
      body={
        <>
          {Object.keys(toolCall.input).length > 0 && (
            <ComposerDataBlock label="Input" copyText={formattedInput}>
              {formattedInput}
            </ComposerDataBlock>
          )}
          {formattedOutput && (
            <ComposerDataBlock
              label={isError ? 'Error' : 'Output'}
              tone={isError ? 'error' : 'default'}
              copyText={formattedOutput}
            >
              {formattedOutput}
            </ComposerDataBlock>
          )}
          {!isCompleted &&
            (interrupted ? (
              <p className={cn('flex items-center gap-1 text-xs text-(--composer-badge-pending-fg)')}>
                <span className="inline-block h-1.5 w-1.5 rounded-full bg-(--composer-dot-pending)" aria-hidden="true" />
                Interrupted — awaiting your reply
              </p>
            ) : stopped ? (
              <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
                <span className="inline-block h-1.5 w-1.5 rounded-full bg-muted-foreground/40" aria-hidden="true" />
                Stopped before finishing
              </p>
            ) : (
              <p className="flex items-center gap-1.5 text-xs text-muted-foreground">
                <span className="inline-block h-1.5 w-1.5 rounded-full bg-(--composer-dot-pending) motion-safe:animate-pulse" aria-hidden="true" />
                Running…
              </p>
            ))}
        </>
      }
    />
  )
})

export default ComposerInlineToolCall
