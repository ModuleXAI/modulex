// Modified for the self-hosted version of ModuleX.
'use client'

import { memo, useCallback, useEffect, useRef, useState } from 'react'
import { useUser } from '@/lib/auth/local-user'
import { ArrowDown, Pause } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { ScrollArea } from '@/components/ui/scroll-area'
import { cn } from '@/lib/utils'
import { useComposerStore } from '@/stores/composer-store'
import { useShallow } from 'zustand/shallow'
import { ChatStoreProvider, type ChatStoreHook } from './chat-store-context'
import { consumeComposerStartFresh } from '@/lib/composer/start-fresh'
import { ComposerChatSelector } from './composer-chat-selector'
import { ComposerMessage } from './composer-message'
import { ComposerInput, type ComposerInputHandle } from './composer-input'
import { ComposerActions } from './composer-actions'
import { ComposerEmptyState } from './ui'
import { AttachmentPreviewDialogs } from './attachments/attachment-preview-dialogs'
import {
  foldAttachmentsIntoMessage,
  getAttachmentPickerAccept,
  MAX_ATTACHMENT_BYTES,
  type Attachment,
} from '@/lib/attachments/attachment-types'
import { notifyRejectedFiles, useAttachments } from '@/lib/attachments/use-attachments'
import { useDropzone } from 'react-dropzone'
import type { WorkflowSchema } from '@/lib/api/workflows'
import { track } from '@/lib/analytics'

export interface ComposerChatProps {
  workflowId: string
  currentSchema: WorkflowSchema
  onSchemaUpdate?: (newSchema: WorkflowSchema) => void
  onWorkflowRefresh?: () => void
  disabled?: boolean
  className?: string
}

// Hysteresis thresholds for the auto-follow state machine. PIN_THRESHOLD is
// "user has scrolled away enough to disengage"; SNAP_THRESHOLD is "user has
// returned to the bottom and we resume following". Keeping the two values
// distinct avoids flicker on small scroll oscillations.
const PIN_THRESHOLD = 96
const SNAP_THRESHOLD = 32

// Shown while a restored chat's transcript is in flight (instead of the
// "start a conversation" empty state, which misreads as "no chat"). Decorative.
function ComposerTranscriptSkeleton() {
  return (
    <div className="space-y-4 px-1" aria-hidden="true">
      {[0, 1, 2].map((i) => (
        <div key={i} className="space-y-2">
          <div className="h-3 w-20 rounded bg-fill-2 motion-safe:animate-pulse" />
          <div className="h-3 w-full rounded bg-fill-3 motion-safe:animate-pulse" />
          <div className="h-3 w-4/5 rounded bg-fill-3 motion-safe:animate-pulse" />
        </div>
      ))}
    </div>
  )
}

// Self-subscribing transcript row: reads ONLY its own message by id, so a streaming
// token (which mutates that one message's content) re-renders just this row while
// the parent — subscribed to the id list, not the array — stays put. ComposerMessage
// is shared with the assistant surface and is intentionally left untouched.
const ComposerMessageRow = memo(function ComposerMessageRow({
  id,
  isLast,
  showDivider = false,
}: {
  id: string
  isLast: boolean
  /**
   * Render a full-width rule above this row. The parent flags every row but
   * the first; the rule paints only above user turns, which reads as a
   * divider between completed assistant turns (Figma 2:3044/2:3715).
   */
  showDivider?: boolean
}) {
  const message = useComposerStore((s) => s.messages.find((m) => m.id === id))
  if (!message) return null
  const isStreaming =
    isLast && message.role === 'ai' && message.running_status === 'running'
  return (
    <>
      {showDivider && message.role === 'human' && (
        <div aria-hidden="true" className="h-px w-full bg-border" />
      )}
      <ComposerMessage message={message} isStreaming={isStreaming} />
    </>
  )
})

export const ComposerChat = memo(function ComposerChat({
  workflowId,
  currentSchema,
  onSchemaUpdate,
  onWorkflowRefresh,
  disabled = false,
  className,
}: ComposerChatProps) {
  const scrollAreaRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<ComposerInputHandle>(null)
  const floatingStackRef = useRef<HTMLDivElement>(null)
  // Auto-follow state machine — see scroll listener below for transitions.
  const autoFollowRef = useRef(true)
  const lastScrollTopRef = useRef(0)
  const [showJump, setShowJump] = useState(false)
  // Measured transcript clearance for the floating bottom stack (null until
  // the first client-side measurement; the pb-[184px] class is the fallback).
  const [bottomClearance, setBottomClearance] = useState<number | null>(null)

  const { user } = useUser()

  // Atomic selectors (not a whole-store subscription): ComposerChat must NOT
  // re-render the full transcript on the high-frequency buildSteps/
  // activeToolCalls/streamingContent writes it never reads. Action identities
  // are stable, so selecting them individually is safe.
  //
  // Subscribe to a referentially-stable id LIST, not the messages array itself, so
  // a streaming token re-renders only the active row (each row self-subscribes by
  // id via ComposerMessageRow) instead of re-running this whole parent per token.
  const messageIds = useComposerStore(useShallow((s) => s.messages.map((m) => m.id)))
  const isRunning = useComposerStore((s) => s.isRunning)
  const hasPendingChanges = useComposerStore((s) => s.hasPendingChanges)
  const error = useComposerStore((s) => s.error)
  // Transcript-load state — drives the skeleton vs empty-state choice below.
  const isLoading = useComposerStore((s) => s.isLoading)
  const awaitingUserInput = useComposerStore((s) => s.awaitingUserInput)
  const setWorkflowId = useComposerStore((s) => s.setWorkflowId)
  const setUserId = useComposerStore((s) => s.setUserId)
  const loadChatHistory = useComposerStore((s) => s.loadChatHistory)
  const startNewChat = useComposerStore((s) => s.startNewChat)
  const sendMessage = useComposerStore((s) => s.sendMessage)
  const cancelRun = useComposerStore((s) => s.cancelRun)
  const fixWithComposerRequest = useComposerStore((s) => s.fixWithComposerRequest)
  const clearFixWithComposerRequest = useComposerStore((s) => s.clearFixWithComposerRequest)

  // -- Feed the Clerk user id into the store so its localStorage helpers
  //    can read/write the per-(org, user) active-chat key. Runs separately
  //    from the workflow-setup effect because user identity is orthogonal
  //    to which workflow is open.
  useEffect(() => {
    setUserId(user?.id ?? null)
  }, [user?.id, setUserId])

  // -- Workflow setup. setWorkflowId wipes per-workflow state when the id
  //    changes; loadChatHistory then either restores the user's last
  //    explicit chat choice from localStorage (the common path on reload /
  //    workflow-switch) or, only as a first-time courtesy, auto-loads the
  //    most recent chat.
  //
  //    Exception: a freshly-created workflow opens on a NEW composer chat. We
  //    call startNewChat() first (it persists the "new chat" intent), so the
  //    subsequent loadChatHistory() restores that intent instead of auto-
  //    loading the user's most-recent (possibly other-workflow) chat.
  useEffect(() => {
    if (workflowId) {
      setWorkflowId(workflowId)
      if (consumeComposerStartFresh(workflowId)) {
        startNewChat()
      }
      loadChatHistory()
    }
  }, [workflowId, setWorkflowId, loadChatHistory, startNewChat])

  // -- Scroll behavior — direction-aware auto-follow state machine.
  //
  //  States:
  //    autoFollowRef = true  → new content scrolls the panel to bottom.
  //    autoFollowRef = false → manual mode: streaming continues but the
  //                            viewport stays where the user put it.
  //
  //  Transitions are driven by scroll-direction relative to the previous
  //  scrollTop reading, with hysteresis:
  //    user scrolls UP and ends > PIN_THRESHOLD from bottom → autoFollow=false
  //    user scrolls back so distance < SNAP_THRESHOLD       → autoFollow=true
  //
  //  Programmatic scroll-to-bottom (driven by the ResizeObserver below or by
  //  the Jump-to-latest button) only moves scrollTop forward, so the up-edge
  //  branch never fires for it.
  const getViewport = useCallback((): HTMLElement | null => {
    return (
      (scrollAreaRef.current?.querySelector(
        '[data-radix-scroll-area-viewport]'
      ) as HTMLElement | null) ?? null
    )
  }, [])

  const scrollToBottom = useCallback(
    (smooth = true) => {
      const viewport = getViewport()
      if (!viewport) return
      viewport.scrollTo({
        top: viewport.scrollHeight,
        behavior: smooth ? 'smooth' : 'auto',
      })
    },
    [getViewport]
  )

  const enableAutoFollow = useCallback(() => {
    autoFollowRef.current = true
    setShowJump(false)
    scrollToBottom(true)
  }, [scrollToBottom])

  // Scroll-direction listener (drives autoFollowRef + showJump)
  useEffect(() => {
    const viewport = getViewport()
    if (!viewport) return
    lastScrollTopRef.current = viewport.scrollTop

    const onScroll = () => {
      const cur = viewport.scrollTop
      const last = lastScrollTopRef.current
      const distance = viewport.scrollHeight - cur - viewport.clientHeight

      if (cur < last && distance > PIN_THRESHOLD) {
        // User scrolled up far enough to disengage auto-follow.
        autoFollowRef.current = false
        setShowJump(true)
      } else if (distance < SNAP_THRESHOLD) {
        // Back near the bottom — resume following.
        autoFollowRef.current = true
        setShowJump(false)
      } else if (!autoFollowRef.current && distance > PIN_THRESHOLD) {
        // Still away from the bottom in manual mode — keep the Jump pill.
        setShowJump(true)
      }

      lastScrollTopRef.current = cur
    }

    viewport.addEventListener('scroll', onScroll, { passive: true })
    return () => viewport.removeEventListener('scroll', onScroll)
  }, [getViewport])

  // Content-size observer (drives auto-scroll while autoFollowRef is true).
  // ResizeObserver fires for streaming chunks even when the messages array
  // reference is unchanged, which is the common case for SSE token streams.
  useEffect(() => {
    const viewport = getViewport()
    if (!viewport) return
    const inner = viewport.firstElementChild as HTMLElement | null
    if (!inner) return

    const ro = new ResizeObserver(() => {
      if (!autoFollowRef.current) return
      // Use `auto` (synchronous) so this doesn't queue a smooth animation
      // that could fight subsequent chunks. scrollTop = max also avoids
      // emitting a "scrolled up" event for the listener above.
      viewport.scrollTop = viewport.scrollHeight - viewport.clientHeight
      lastScrollTopRef.current = viewport.scrollTop
    })
    ro.observe(inner)
    return () => ro.disconnect()
  }, [getViewport])

  // The floating stack grows (textarea auto-grow, pending-changes bar, jump
  // pill), so the transcript clearance is measured, not fixed: distance from
  // the stack's top edge to the panel bottom (this includes the stack's
  // bottom offset) plus a 12px gap. Padding changes resize the transcript
  // content, which fires the content-size observer above — so a pinned
  // viewport stays pinned when the stack grows.
  useEffect(() => {
    const stack = floatingStackRef.current
    const panel = stack?.parentElement
    if (!stack || !panel) return

    const measure = () => {
      const clearance =
        panel.getBoundingClientRect().bottom - stack.getBoundingClientRect().top
      setBottomClearance(Math.ceil(clearance) + 12)
    }

    measure()
    const ro = new ResizeObserver(measure)
    ro.observe(stack)
    return () => ro.disconnect()
  }, [])

  // First load — pin to bottom synchronously so the user lands on the latest.
  useEffect(() => {
    if (messageIds.length > 0 && autoFollowRef.current) {
      scrollToBottom(false)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []) // intentionally on-mount only; the ResizeObserver handles updates

  // Attachments (reference BoxInput port): one state machine + one dropzone
  // for the side-peek chat surface.
  const {
    attachments,
    addFiles,
    addPastedText,
    remove: removeAttachment,
    updateContent: updateAttachmentContent,
    clear: clearAttachments,
    isConverting,
  } = useAttachments()
  const [previewAttachment, setPreviewAttachment] = useState<Attachment | null>(null)

  const { getRootProps, getInputProps, isDragActive, open: openFilePicker } = useDropzone({
    accept: getAttachmentPickerAccept(),
    noClick: true,
    noKeyboard: true,
    maxSize: MAX_ATTACHMENT_BYTES,
    onDrop: addFiles,
    onDropRejected: notifyRejectedFiles,
  })

  // -- Send / Stop
  const handleSendMessage = useCallback(
    async (message: string) => {
      track('workflow_composer_message_sent', { workflow_id: workflowId })
      // Fold attachment contents into the request; the bubble keeps the typed
      // text + chips. Only a consumed turn (optimistic append happened — e.g.
      // not rate-limited) clears the tray.
      const sent = attachments.filter((a) => a.status === 'done')
      const options =
        sent.length > 0
          ? { apiMessage: foldAttachmentsIntoMessage(message, sent), attachments: sent }
          : undefined
      const before = useComposerStore.getState().messages.length
      const result = sendMessage(
        message,
        (schema) => {
          onSchemaUpdate?.(schema)
          onWorkflowRefresh?.()
        },
        options
      )
      if (useComposerStore.getState().messages.length > before) {
        clearAttachments()
      }
      await result
    },
    [
      sendMessage,
      onSchemaUpdate,
      onWorkflowRefresh,
      workflowId,
      attachments,
      clearAttachments,
    ]
  )

  const handleStopBuild = useCallback(() => {
    cancelRun()
  }, [cancelRun])

  const handleSuggestion = useCallback((text: string) => {
    inputRef.current?.setValueAndFocus(text)
  }, [])

  // "Fix with Composer" handoff that had no model resolvable: pre-fill the
  // diagnostic message and prompt for a model instead of firing a modelless
  // run. The store holds it until this surface mounts (the chat tab may have
  // been closed when the user clicked Fix with Composer from the run view).
  useEffect(() => {
    if (!fixWithComposerRequest) return
    inputRef.current?.promptForModel(fixWithComposerRequest.message)
    clearFixWithComposerRequest()
  }, [fixWithComposerRequest, clearFixWithComposerRequest])

  return (
    <ChatStoreProvider store={useComposerStore as unknown as ChatStoreHook}>
    <div
      className={cn('relative flex flex-col h-full text-foreground', className)}
      data-composer-chat=""
      data-running={isRunning || undefined}
      data-awaiting={awaitingUserInput || undefined}
    >
      <AttachmentPreviewDialogs
        attachment={previewAttachment}
        onClose={() => setPreviewAttachment(null)}
        onConfirm={updateAttachmentContent}
        onRemove={removeAttachment}
      />
      {/* Chat selector + awaiting-reply status — PINNED above the transcript (QA
          ruling 2026-07-16: must stay visible as messages grow; supersedes
          the in-content placement read from the mock). Same chrome, just
          outside the scroll region. */}
      <div className="shrink-0 space-y-2 px-5 pt-2">
        <ComposerChatSelector workflowId={workflowId} />
        {awaitingUserInput && (
          <Badge
            variant="outline"
            role="status"
            aria-live="polite"
            className="border-(--composer-badge-pending-border) bg-transparent text-(--composer-badge-pending-fg) gap-1 rounded-[5px] text-2xs font-mono font-normal px-[7px] py-[3px] leading-[14.5px]"
          >
            <Pause size={10} strokeWidth={2} aria-hidden="true" />
            Awaiting reply
          </Badge>
        )}
      </div>

      {/* Transcript — scrolls beneath the pinned selector; the input card
          floats over the bottom as an absolute overlay. */}
      <div className="relative flex-1 min-w-0 min-h-0">
        <ScrollArea
          ref={scrollAreaRef}
          className={cn(
            'h-full px-5',
            // Radix wraps its viewport children in <div style="min-width:100%;
            // display:table"> which makes wide content (long URLs, tables,
            // JSON dumps) push the panel wider than its parent. Override the
            // inner wrapper to a block container that respects the panel.
            '[&_[data-radix-scroll-area-viewport]>div]:block!',
            '[&_[data-radix-scroll-area-viewport]>div]:min-w-0!',
            '[&_[data-radix-scroll-area-viewport]>div]:max-w-full!'
          )}
        >
          {/* pb clears the floating input card overlaying the bottom; the
              class is the SSR/first-paint fallback, replaced by the measured
              stack clearance once the ResizeObserver reports. */}
          <div
            className="pt-2 pb-[184px] space-y-4 min-w-0 max-w-full"
            style={
              bottomClearance !== null
                ? { paddingBottom: bottomClearance }
                : undefined
            }
          >
            <div
              className="space-y-4 min-w-0 max-w-full"
              role="log"
              aria-label="Composer transcript"
              aria-live="polite"
            >
              {messageIds.length === 0 ? (
                isLoading ? (
                  <ComposerTranscriptSkeleton />
                ) : (
                  <ComposerEmptyState
                    onSuggestion={handleSuggestion}
                  />
                )
              ) : (
                messageIds.map((id, index) => (
                  <ComposerMessageRow
                    key={id}
                    id={id}
                    isLast={index === messageIds.length - 1}
                    showDivider={index > 0}
                  />
                ))
              )}

              {error && (
                <div
                  role="alert"
                  className="flex items-start gap-2 rounded-md border border-destructive/30 bg-destructive/10 text-destructive px-2.5 py-2 text-xs leading-relaxed"
                >
                  <span
                    aria-hidden="true"
                    className="mt-[3px] inline-block h-1.5 w-1.5 rounded-full bg-destructive flex-shrink-0"
                  />
                  <span className="flex-1">{error}</span>
                </div>
              )}
            </div>
          </div>
        </ScrollArea>

        {/* Floating bottom stack (Figma 2:3088): jump pill, pending-changes
            bar, and the input card ride together over the transcript. */}
        <div
          ref={floatingStackRef}
          className="pointer-events-none absolute inset-x-[10px] bottom-2 z-10 flex flex-col gap-2"
        >
          {/* Jump-to-latest button — re-enables auto-follow when clicked. */}
          {showJump && messageIds.length > 0 && (
            <div className="flex justify-center">
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={enableAutoFollow}
                className={cn(
                  'pointer-events-auto h-6 px-2 gap-1 text-xs rounded-full',
                  'bg-(--bg-overlay) border-(--border-default) shadow-md',
                  'hover:bg-(--bg-elevated)'
                )}
                aria-label="Jump to latest message"
              >
                <ArrowDown size={12} strokeWidth={1.5} aria-hidden="true" />
                <span>Jump to latest</span>
              </Button>
            </div>
          )}

          {/* Pending-changes action bar */}
          {hasPendingChanges && !isRunning && (
            <div className="pointer-events-auto rounded-[10px] border border-(--peek-card-border) bg-(--field-bg) px-2.5 py-1.5 drop-shadow-lg">
              <ComposerActions
                onWorkflowRefresh={onWorkflowRefresh}
                onSchemaUpdate={onSchemaUpdate}
              />
            </div>
          )}

          {/* Composer surface — the box wrapper is the drop target (in-box
              affordance; deliberate deviation from the page-wide zone). */}
          <div {...getRootProps({ className: 'pointer-events-auto relative' })}>
            <input {...getInputProps()} />
            <ComposerInput
              ref={inputRef}
              onSend={handleSendMessage}
              onStop={handleStopBuild}
              isLoading={isRunning}
              disabled={disabled}
              variant="floating"
              attachments={attachments}
              onAttachClick={openFilePicker}
              onAttachFiles={addFiles}
              onAttachPastedText={addPastedText}
              onRemoveAttachment={removeAttachment}
              onOpenAttachment={setPreviewAttachment}
              attachmentsConverting={isConverting}
              dropActive={isDragActive}
            />
          </div>
        </div>
      </div>
    </div>
    </ChatStoreProvider>
  )
})

export default ComposerChat
