'use client'

import { memo, useEffect, useMemo, useRef, useState } from 'react'
import { AlertTriangle, RotateCw, Sparkles } from 'lucide-react'
import { cn } from '@/lib/utils'
import { isRetryableErrorCode } from '@/lib/chat/error-codes'
import { useComposerStore } from '@/stores/composer-store'
import { Button } from '@/components/ui/button'
import type {
  ComposerMessage as ComposerMessageType,
  ToolCallContentBlock,
  ToolResultContentBlock,
  UserInputRequest,
  UserInputRequestContentBlock,
  UserInputResponseContentBlock,
} from '@/lib/types/composer'
import { ComposerWorkflowChanges } from './composer-workflow-changes'
import { ComposerInlineToolCall } from './composer-inline-tool-call'
import { ComposerUserInputWidget } from './composer-user-input-widget'
import { ComposerUserInputResponse } from './composer-user-input-response'
import { ComposerProse, ComposerStatusBadge } from './ui'
import { AttachmentPreviewDialogs } from './attachments/attachment-preview-dialogs'
import { AttachmentStrip } from './attachments/attachment-strip'
import type { Attachment } from '@/lib/attachments/attachment-types'

// ----------------------------------------------------------------------------
// Streaming-state word rotation
// ----------------------------------------------------------------------------

const STREAMING_WORDS = [
  'Thinking',
  'Generating',
  'Crafting',
  'Building',
  'Creating',
  'Composing',
  'Designing',
  'Brewing',
  'Cooking',
  'Vibing',
  'Processing',
  'Analyzing',
  'Computing',
  'Pondering',
  'Imagining',
  'Dreaming',
  'Manifesting',
  'Conjuring',
  'Synthesizing',
  'Architecting',
  'Engineering',
  'Assembling',
  'Weaving',
  'Sculpting',
  'Painting',
  'Orchestrating',
  'Harmonizing',
  'Channeling',
  'Materializing',
  'Rendering',
]

export function getRandomStreamingWord(): string {
  return STREAMING_WORDS[Math.floor(Math.random() * STREAMING_WORDS.length)]
}

// ----------------------------------------------------------------------------
// Content-block grouping
// ----------------------------------------------------------------------------

interface ToolCallGroup {
  toolCall: ToolCallContentBlock
  toolResult?: ToolResultContentBlock
}

export type ProcessedBlock =
  | { type: 'text'; text: string }
  | { type: 'tool_group'; group: ToolCallGroup; interrupted?: boolean; stopped?: boolean }
  | { type: 'user_input_request'; block: UserInputRequestContentBlock }
  | {
      type: 'user_input_response'
      block: UserInputResponseContentBlock
      request?: UserInputRequest
    }

export function processContent(message: ComposerMessageType): ProcessedBlock[] {
  if (!Array.isArray(message.content)) return []

  const result: ProcessedBlock[] = []
  const pendingToolCalls = new Map<string, ToolCallContentBlock>()

  for (const block of message.content) {
    if (block.type === 'text') {
      result.push({ type: 'text', text: block.text })
    } else if (block.type === 'tool_call') {
      pendingToolCalls.set(block.tool_call_id, block)
      result.push({ type: 'tool_group', group: { toolCall: block } })
    } else if (block.type === 'tool_result') {
      const groupIndex = result.findIndex(
        (r) =>
          r.type === 'tool_group' &&
          r.group.toolCall.tool_call_id === block.tool_call_id
      )
      if (groupIndex !== -1) {
        ;(result[groupIndex] as Extract<ProcessedBlock, { type: 'tool_group' }>).group.toolResult =
          block
      }
    } else if (block.type === 'user_input_request') {
      result.push({ type: 'user_input_request', block })
    } else if (block.type === 'user_input_response') {
      const requestBlock = message.content.find(
        (b): b is UserInputRequestContentBlock =>
          b.type === 'user_input_request' &&
          b.request.request_id === block.request_id
      )
      result.push({
        type: 'user_input_response',
        block,
        request: requestBlock?.request,
      })
    }
  }

  // Post-pass: a stream that ends without a tool_result leaves orphan tool_call
  // blocks that would otherwise spin forever. Two distinct reasons:
  //  - interrupted: an interrupt() inside a tool (HITL pause) — the block
  //    precedes a user_input_request, or the message is flagged interrupted.
  //  - stopped: the user pressed Stop; the backend persists the partial blocks
  //    with running_status 'cancelled' (brief 2026-06-22). Rendered as
  //    "Stopped" (label only — the status value stays 'cancelled').
  const firstUserInputIdx = result.findIndex((r) => r.type === 'user_input_request')
  const messageIsInterrupted = message.running_status === 'interrupted'
  const messageIsCancelled = message.running_status === 'cancelled'
  for (let i = 0; i < result.length; i++) {
    const item = result[i]
    if (item.type === 'tool_group' && !item.group.toolResult) {
      const orphanedByHITL = firstUserInputIdx !== -1 && i < firstUserInputIdx
      if (orphanedByHITL || messageIsInterrupted) item.interrupted = true
      else if (messageIsCancelled) item.stopped = true
    }
  }

  return result
}

// ----------------------------------------------------------------------------
// Interrupted-turn display grouping (render-only)
// ----------------------------------------------------------------------------

// One amber card wraps an interrupted tool_group together with the text
// block(s) immediately preceding it in the same turn (Figma 2:3046/2:3717).
// Pure presentation pass over ProcessedBlock[] — the data model is untouched.
type DisplayBlock =
  | { kind: 'block'; block: ProcessedBlock; index: number }
  | {
      kind: 'interrupted_card'
      texts: string[]
      group: Extract<ProcessedBlock, { type: 'tool_group' }>
      index: number
    }

export function groupInterruptedBlocks(blocks: ProcessedBlock[]): DisplayBlock[] {
  const out: DisplayBlock[] = []
  for (let i = 0; i < blocks.length; i++) {
    const block = blocks[i]
    if (block.type === 'tool_group' && block.interrupted) {
      const texts: string[] = []
      while (out.length > 0) {
        const prev = out[out.length - 1]
        if (prev.kind === 'block' && prev.block.type === 'text' && prev.block.text) {
          texts.unshift(prev.block.text)
          out.pop()
        } else {
          break
        }
      }
      out.push({ kind: 'interrupted_card', texts, group: block, index: i })
    } else {
      out.push({ kind: 'block', block, index: i })
    }
  }
  return out
}

// ----------------------------------------------------------------------------
// User message
// ----------------------------------------------------------------------------

export const UserMessage = memo(function UserMessage({
  text,
  attachments,
}: {
  text: string
  /** Client-only v1 chips (live-session sends; history reloads lose them). */
  attachments?: Attachment[]
}) {
  // Read-only preview per turn (reference MessageUser: clicking a sent chip
  // opens the same dialogs, minus editing/removal).
  const [preview, setPreview] = useState<Attachment | null>(null)
  const hasAttachments = Boolean(attachments?.length)

  return (
    <div
      className="flex flex-col items-end gap-1 min-w-0 max-w-full"
      data-composer-message="user"
    >
      {hasAttachments && (
        <AttachmentStrip
          attachments={attachments!}
          onOpen={setPreview}
          className="max-w-[82%]"
        />
      )}
      {text.length > 0 && (
        <div
          className={cn(
            'group/user min-w-0 max-w-[82%] self-end rounded-lg px-3 py-2 text-foreground',
            'border border-(--border-subtle)',
            'bg-[color-mix(in_oklch,var(--primary)_6%,var(--bg-surface))]'
          )}
        >
          <p className="text-[12.5px] leading-[1.55] whitespace-pre-wrap wrap-break-word wrap-anywhere">
            {text}
          </p>
        </div>
      )}
      <AttachmentPreviewDialogs
        attachment={preview}
        onClose={() => setPreview(null)}
        readOnly
      />
    </div>
  )
})

// ----------------------------------------------------------------------------
// Streaming pip
// ----------------------------------------------------------------------------

export function StreamingPip({ word }: { word: string }) {
  return (
    <div
      className="flex items-center gap-1.5 text-xs text-muted-foreground"
      role="status"
      aria-live="polite"
    >
      <Sparkles
        size={14}
        strokeWidth={1.5}
        className="text-primary motion-safe:animate-sparkle"
        aria-hidden="true"
      />
      <span className="italic">{word}…</span>
    </div>
  )
}

// ----------------------------------------------------------------------------
// Main component
// ----------------------------------------------------------------------------

interface ComposerMessageProps {
  message: ComposerMessageType
  isStreaming?: boolean
}

export const ComposerMessage = memo(function ComposerMessage({
  message,
  isStreaming = false,
}: ComposerMessageProps) {
  const isUser = message.role === 'human'
  const isError = message.running_status === 'error'
  const isCancelled = message.running_status === 'cancelled'

  // Offer Retry only on the last turn, only for the transient-provider error
  // codes, and only while idle. error_code rides on the message (set by the store
  // from the terminal SSE event); missing/non-retryable codes show no button.
  const retryLastRun = useComposerStore((s) => s.retryLastRun)
  const isLastMessage = useComposerStore(
    (s) => s.messages[s.messages.length - 1]?.id === message.id
  )
  const storeIsRunning = useComposerStore((s) => s.isRunning)
  const canRetry =
    !isStreaming && isError && isLastMessage && !storeIsRunning && isRetryableErrorCode(message.error_code)

  const [streamingWord, setStreamingWord] = useState(() => getRandomStreamingWord())
  const lastBlockTypeRef = useRef<string | null>(null)

  const processedContent = useMemo(() => processContent(message), [message])
  const displayBlocks = useMemo(
    () => groupInterruptedBlocks(processedContent),
    [processedContent]
  )

  const lastBlockType = useMemo(() => {
    if (processedContent.length === 0) return null
    return processedContent[processedContent.length - 1]?.type ?? null
  }, [processedContent])

  // Rotate the streaming word when the streaming block type changes
  useEffect(() => {
    if (!isStreaming) return
    if (lastBlockType && lastBlockType !== lastBlockTypeRef.current) {
      setStreamingWord(getRandomStreamingWord())
      lastBlockTypeRef.current = lastBlockType
    }
  }, [isStreaming, lastBlockType])

  useEffect(() => {
    if (!isStreaming) lastBlockTypeRef.current = null
  }, [isStreaming])

  if (isUser) {
    const textContent = processedContent
      .filter((b): b is Extract<ProcessedBlock, { type: 'text' }> => b.type === 'text')
      .map((b) => b.text)
      .join('\n')
    return <UserMessage text={textContent} attachments={message.attachments} />
  }

  // Empty assistant message with only a streaming indicator (early stream)
  const isOnlyStreaming = isStreaming && processedContent.length === 0

  return (
    <div
      className="space-y-2 min-w-0 max-w-full"
      data-composer-message="ai"
      data-streaming={isStreaming || undefined}
      data-status={message.running_status ?? undefined}
    >
      {isOnlyStreaming && <StreamingPip word={streamingWord} />}

      {displayBlocks.map((item) => {
        if (item.kind === 'interrupted_card') {
          const { texts, group } = item
          return (
            <div
              key={`interrupt-${group.group.toolCall.tool_call_id}`}
              data-composer-interrupt-card=""
              className="rounded-[9px] border border-(--composer-interrupt-border) bg-(--composer-interrupt-bg) p-[13px] min-w-0 max-w-full"
            >
              {texts.length > 0 && (
                <div className="flex items-start gap-1.5 min-w-0">
                  <AlertTriangle
                    size={15}
                    strokeWidth={1.5}
                    className="mt-0.5 flex-shrink-0 text-(--composer-badge-pending-fg)"
                    aria-hidden="true"
                  />
                  <ComposerProse
                    className={cn(
                      'flex-1',
                      // Mock anatomy: 13px Medium title line, 12px muted body.
                      '[&_p:first-of-type]:font-medium',
                      '[&_p:not(:first-of-type)]:text-xs [&_p:not(:first-of-type)]:text-(--peek-muted)'
                    )}
                  >
                    {texts.join('\n\n')}
                  </ComposerProse>
                </div>
              )}
              <div className={cn('min-w-0', texts.length > 0 && 'pt-2')}>
                <ComposerInlineToolCall
                  toolCall={group.group.toolCall}
                  toolResult={group.group.toolResult}
                  interrupted
                />
              </div>
            </div>
          )
        }

        const block = item.block
        const index = item.index

        if (block.type === 'text' && block.text) {
          return (
            <ComposerProse
              key={`text-${index}`}
              tone={isError ? 'destructive' : isCancelled ? 'muted' : 'default'}
            >
              {block.text}
            </ComposerProse>
          )
        }

        if (block.type === 'tool_group') {
          return (
            <ComposerInlineToolCall
              key={`tool-${block.group.toolCall.tool_call_id}`}
              toolCall={block.group.toolCall}
              toolResult={block.group.toolResult}
              interrupted={block.interrupted}
              stopped={block.stopped}
            />
          )
        }

        if (block.type === 'user_input_request') {
          return (
            <ComposerUserInputWidget
              key={`uirq-${block.block.request.request_id}`}
              block={block.block}
            />
          )
        }

        if (block.type === 'user_input_response') {
          return (
            <ComposerUserInputResponse
              key={`uirsp-${block.block.request_id}-${index}`}
              block={block.block}
              request={block.request}
            />
          )
        }

        return null
      })}

      {/* Streaming indicator below content blocks (when there's already content streaming in) */}
      {isStreaming && !isOnlyStreaming && <StreamingPip word={streamingWord} />}

      {/* Final-status chip — non-streaming + error/cancelled. The 'cancelled'
          kind keeps its muted tone; the label reads "Stopped" to match the
          Stop button (the running_status value stays 'cancelled'). */}
      {!isStreaming && (isError || isCancelled) && (
        <div className="flex flex-wrap items-center gap-2">
          <ComposerStatusBadge
            kind={isError ? 'failed' : 'cancelled'}
            label={isError ? 'Run failed' : 'Stopped'}
          />
          {canRetry && (
            <Button
              variant="outline"
              size="sm"
              className="h-7 gap-1.5 text-xs"
              onClick={() => void retryLastRun()}
            >
              <RotateCw className="size-3.5" aria-hidden="true" />
              Retry
            </Button>
          )}
        </div>
      )}

      {/* Workflow changes — project-specific summary (analogue of ref event 24) */}
      {message.workflow_changes && (
        <ComposerWorkflowChanges changes={message.workflow_changes} />
      )}
    </div>
  )
})

export default ComposerMessage
