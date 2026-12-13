'use client'

import { memo, useEffect, useMemo, useRef, useState } from 'react'
import { RotateCw } from 'lucide-react'
import type { AssistantMessage as AssistantMessageType } from '@/lib/types/assistant'
import { isRetryableErrorCode } from '@/lib/chat/error-codes'
import { Button } from '@/components/ui/button'
import {
  getRandomStreamingWord,
  processContent,
  StreamingPip,
  UserMessage,
  type ProcessedBlock,
} from '@/components/composer/composer-message'
import { ComposerProse, ComposerStatusBadge } from '@/components/composer/ui'
import { ComposerUserInputResponse } from '@/components/composer/composer-user-input-response'
import { planAssistantBlocks } from '@/lib/assistant/tool-presentation'
import { useAssistantStore } from '@/stores/assistant-store'
import { AssistantActionCard } from './assistant-action-card'
import { AssistantKnowledgeSearch } from './assistant-knowledge-search'
import { AssistantLookupStep } from './assistant-lookup-step'
import { AssistantUserInputWidget } from './assistant-user-input-widget'

/**
 * Assistant transcript message renderer.
 *
 * Reuses the composer's pure content-block reducer (processContent) and the
 * streaming pip / user bubble, then runs the assistant-only presentation plan
 * (lib/assistant/tool-presentation) over the blocks: internal lookups collapse
 * into one muted row, execute_integration_tool renders as a branded action
 * card, search_knowledge as a sources row, and execute calls awaiting their
 * write-approval gate are folded into the Tier-3 approval card. HITL questions
 * go to the assistant's widget (which adds the action-approval card, §5.2).
 * No workflow_changes block — the assistant has no canvas.
 */
interface AssistantMessageProps {
  message: AssistantMessageType
  isStreaming?: boolean
}

export const AssistantMessageView = memo(function AssistantMessageView({
  message,
  isStreaming = false,
}: AssistantMessageProps) {
  const isUser = message.role === 'human'
  // The executor has been observed persisting 'failed' where the type says
  // 'error' — accept both so dead runs don't lose their failure badge.
  const runningStatus = message.running_status as string | null | undefined
  const isError = runningStatus === 'error' || runningStatus === 'failed'
  const isCancelled = runningStatus === 'cancelled'
  const isTerminal = !!runningStatus && runningStatus !== 'running'

  // Offer Retry only on the last turn, only for the transient-provider error
  // codes, and only while idle. error_code rides on the message (set by the store
  // from the terminal SSE event); missing/non-retryable codes show no button.
  const retryLastRun = useAssistantStore((s) => s.retryLastRun)
  const isLastMessage = useAssistantStore(
    (s) => s.messages[s.messages.length - 1]?.id === message.id
  )
  const storeIsRunning = useAssistantStore((s) => s.isRunning)
  const canRetry =
    !isStreaming && isError && isLastMessage && !storeIsRunning && isRetryableErrorCode(message.error_code)

  const [streamingWord, setStreamingWord] = useState(() => getRandomStreamingWord())
  const lastBlockTypeRef = useRef<string | null>(null)

  const processedContent = useMemo(() => processContent(message), [message])
  const plan = useMemo(
    () => planAssistantBlocks(processedContent, { terminal: isTerminal }),
    [processedContent, isTerminal]
  )

  const lastBlockType = useMemo(() => {
    if (plan.length === 0) return null
    return plan[plan.length - 1]?.type ?? null
  }, [plan])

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

  const isOnlyStreaming = isStreaming && plan.length === 0

  return (
    <div
      className="space-y-2 min-w-0 max-w-full"
      data-assistant-message="ai"
      data-streaming={isStreaming || undefined}
      data-status={message.running_status ?? undefined}
    >
      {isOnlyStreaming && <StreamingPip word={streamingWord} />}

      {plan.map((block, index) => {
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

        if (block.type === 'action') {
          return (
            <AssistantActionCard
              key={`tool-${block.key}`}
              toolCall={block.toolCall}
              toolResult={block.toolResult}
              view={block.view}
            />
          )
        }

        if (block.type === 'search') {
          return <AssistantKnowledgeSearch key={`tool-${block.key}`} view={block.view} />
        }

        if (block.type === 'lookups') {
          return (
            <AssistantLookupStep
              key={`lookups-${block.key}`}
              items={block.items}
              running={block.running}
              label={block.label}
            />
          )
        }

        if (block.type === 'user_input_request') {
          return (
            <AssistantUserInputWidget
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

      {isStreaming && !isOnlyStreaming && <StreamingPip word={streamingWord} />}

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
    </div>
  )
})

interface AssistantMessageRowProps {
  id: string
  isLast: boolean
}

/**
 * Streaming render-isolation seam. Subscribes to ONE message by id, so a token
 * write (which rebuilds only the in-flight tail message object, leaving settled
 * message refs intact) re-renders only the tail row. The parent maps over a
 * referentially-stable id list (useShallow) and therefore never re-renders per
 * token; settled rows keep a stable message reference and bail. `isLast` (from
 * the stable id list) marks which row is the streaming tail.
 */
export const AssistantMessageRow = memo(function AssistantMessageRow({
  id,
  isLast,
}: AssistantMessageRowProps) {
  const message = useAssistantStore((s) => s.messages.find((m) => m.id === id))
  if (!message) return null
  const isStreaming =
    isLast && message.role === 'ai' && message.running_status === 'running'
  return <AssistantMessageView message={message} isStreaming={isStreaming} />
})

export default AssistantMessageView
