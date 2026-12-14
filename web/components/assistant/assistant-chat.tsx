// Modified for the self-hosted version of ModuleX.
'use client'

import { memo, useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useRouter } from 'next/navigation'
import { ArrowDown, Loader2, Pause, Trash2 } from 'lucide-react'
import { toast } from 'sonner'
import { track } from '@/lib/analytics'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { ScrollArea } from '@/components/ui/scroll-area'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { HeadBar } from '@/components/shell/head-bar'
import { cn } from '@/lib/utils'
import { statusBadgeClass, statusBorderClass } from '@/lib/status-styles'
import { useShallow } from 'zustand/shallow'
import { useAssistantStore } from '@/stores/assistant-store'
import { useDeleteAssistantChats, useAssistantChatsSync } from '@/hooks/use-assistant-chats'
import {
  ChatStoreProvider,
  type ChatStoreHook,
} from '@/components/composer/chat-store-context'
import { ComposerInput, type ComposerInputHandle } from '@/components/composer/composer-input'
import { AttachmentPreviewDialogs } from '@/components/composer/attachments/attachment-preview-dialogs'
import {
  foldAttachmentsIntoMessage,
  getAttachmentPickerAccept,
  MAX_ATTACHMENT_BYTES,
  type Attachment,
} from '@/lib/attachments/attachment-types'
import { notifyRejectedFiles, useAttachments } from '@/lib/attachments/use-attachments'
import { useDropzone } from 'react-dropzone'
import {
  ONBOARDING_SEED_EVENT,
  consumeOnboardingSeedPrompt,
} from '@/lib/onboarding/seed-prompt'
import { AssistantMessageRow } from './assistant-message'
import { AssistantEmptyState } from './assistant-empty-state'

// Hysteresis thresholds for the auto-follow scroll state machine (see below).
const PIN_THRESHOLD = 96
const SNAP_THRESHOLD = 32
// Distance from the top (px) at which to lazily load the previous message page.
const LOAD_OLDER_THRESHOLD = 240

const ROTATING_HINTS = [
  'Ask anything…',
  'Try: "List my GitHub repos"',
  'Try: "What can I connect?"',
  'Try: "Ask about my documents"',
]

function TranscriptSkeleton() {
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

export interface AssistantChatProps {
  // The chat id from the route, or "new" for a fresh conversation (the `/` page).
  id: string
  className?: string
}

export const AssistantChat = memo(function AssistantChat({ id, className }: AssistantChatProps) {
  const router = useRouter()

  const scrollAreaRef = useRef<HTMLDivElement>(null)
  const inputRef = useRef<ComposerInputHandle>(null)
  const autoFollowRef = useRef(true)
  const lastScrollTopRef = useRef(0)
  // Captured at the moment an older-page load is triggered, so a useLayoutEffect
  // can restore scroll position after the prepend (keeps the viewport from
  // jumping). Tagged with the chat id so a stale anchor from a chat we've left
  // can't move the newly-loaded chat's scroll.
  const prependAnchorRef = useRef<{ chatId: string; height: number; top: number } | null>(null)
  const [showJump, setShowJump] = useState(false)
  const [deleteDialogOpen, setDeleteDialogOpen] = useState(false)

  // Subscribe to a referentially-stable id list (useShallow) — NOT the messages
  // array. The array gets a new reference on every streaming token, but the id
  // list is unchanged during a stream, so this parent never re-renders per token.
  // Each row subscribes to its own message (AssistantMessageRow), so only the
  // in-flight tail re-renders. See assistant-message.tsx for the full rationale.
  const messageIds = useAssistantStore(useShallow((s) => s.messages.map((m) => m.id)))
  const isRunning = useAssistantStore((s) => s.isRunning)
  const awaitingUserInput = useAssistantStore((s) => s.awaitingUserInput)
  const isLoading = useAssistantStore((s) => s.isLoading)
  const error = useAssistantStore((s) => s.error)
  const currentChatId = useAssistantStore((s) => s.currentChatId)
  const currentChatTitle = useAssistantStore((s) => s.currentChatTitle)
  const loadChat = useAssistantStore((s) => s.loadChat)
  const startNewChat = useAssistantStore((s) => s.startNewChat)
  const sendMessage = useAssistantStore((s) => s.sendMessage)
  const cancelRun = useAssistantStore((s) => s.cancelRun)
  const isLoadingOlder = useAssistantStore((s) => s.isLoadingOlder)
  const deleteChats = useDeleteAssistantChats()

  // Invalidate the React-Query-owned chat list when the store creates a new chat.
  useAssistantChatsSync()

  // The "new chat" landing shows only with no messages and no in-flight load
  // (an existing chat still loading keeps the skeleton + docked composer).
  // hasMessages also gates the scroll machinery, which has no viewport to bind
  // until the transcript branch mounts.
  const hasMessages = messageIds.length > 0
  // Gate on id === 'new' too: a direct load of /chat/[id] paints one frame with
  // the store still at defaults (messages [], isLoading false) before the
  // route-load effect flips isLoading — without this guard the full-screen
  // landing would flash before the skeleton. Existing chats always have >= 1
  // message, so this never hides a legitimately-empty loaded chat.
  const isEmptyNewChat = id === 'new' && !hasMessages && !isLoading

  // Set when a send originates from the centered empty-state composer, so focus
  // can move to the docked composer after the one-time empty→transcript remount.
  const sentFromEmptyRef = useRef(false)

  // Route-driven load: `/` opens a fresh chat; `/chat/{id}` loads that chat.
  // Re-runs when the route id changes (sidebar navigation between chats).
  useEffect(() => {
    if (id === 'new') {
      startNewChat()
    } else {
      loadChat(id)
    }
  }, [id, startNewChat, loadChat])

  // A failed load of an existing chat (deleted/missing → backend 404) shouldn't
  // strand the user on a dead /chat/{id} URL. Send them to a fresh chat instead
  // of showing an error/404. replace() so Back doesn't return to the dead URL.
  useEffect(() => {
    if (id !== 'new' && error && !isLoading && messageIds.length === 0) {
      toast.error('Chat not found', { description: 'It may have been deleted.' })
      router.replace('/')
    }
  }, [id, error, isLoading, messageIds.length, router])

  // Promote a fresh chat's URL after its first message: on the `/` page (id ===
  // 'new'), once currentChatId becomes real, swap `/` → `/chat/{id}` without a
  // remount (the store + SSE persist). Gated on the route id — for an existing
  // `/chat/[id]` route the URL is already correct, and gating here prevents a
  // late/stale loadChat resolution from replaceState-ing the address bar onto a
  // chat the user already navigated away from.
  useEffect(() => {
    if (typeof window === 'undefined') return
    if (id !== 'new' || !currentChatId) return
    const target = `/chat/${currentChatId}`
    if (window.location.pathname !== target) {
      window.history.replaceState(null, '', target)
    }
  }, [id, currentChatId])

  // "New chat" while already on `/` dispatches reset-to-new-chat (no navigation),
  // so the surface must reset in place. (When not on `/`, the sidebar also
  // router.push('/') which remounts here with id="new".)
  useEffect(() => {
    const handler = () => startNewChat()
    window.addEventListener('reset-to-new-chat', handler)
    return () => window.removeEventListener('reset-to-new-chat', handler)
  }, [startNewChat])

  // Onboarding handoff: the overlay closes and plants the user's chosen starter
  // prompt in the composer (prefill + focus, never auto-send). One-shot read on
  // mount covers a remount/navigation race; the event covers the common case of
  // this surface already sitting under the overlay.
  useEffect(() => {
    const consume = () => {
      const text = consumeOnboardingSeedPrompt()
      if (text) inputRef.current?.setValueAndFocus(text)
    }
    consume()
    window.addEventListener(ONBOARDING_SEED_EVENT, consume)
    return () => window.removeEventListener(ONBOARDING_SEED_EVENT, consume)
  }, [])

  // Org switch: the loaded chat belongs to the previous org. The store resets
  // itself (its own listener); send the user back to a fresh `/`.
  useEffect(() => {
    const handler = () => router.push('/')
    window.addEventListener('organization-changed', handler)
    return () => window.removeEventListener('organization-changed', handler)
  }, [router])

  // -- Auto-follow scroll state machine (mirrors composer-chat).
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
      viewport.scrollTo({ top: viewport.scrollHeight, behavior: smooth ? 'smooth' : 'auto' })
    },
    [getViewport]
  )

  const enableAutoFollow = useCallback(() => {
    autoFollowRef.current = true
    setShowJump(false)
    scrollToBottom(true)
  }, [scrollToBottom])

  useEffect(() => {
    const viewport = getViewport()
    if (!viewport) return
    lastScrollTopRef.current = viewport.scrollTop

    const onScroll = () => {
      const cur = viewport.scrollTop
      const last = lastScrollTopRef.current
      const distance = viewport.scrollHeight - cur - viewport.clientHeight

      if (cur < last && distance > PIN_THRESHOLD) {
        autoFollowRef.current = false
        setShowJump(true)
      } else if (distance < SNAP_THRESHOLD) {
        autoFollowRef.current = true
        setShowJump(false)
      } else if (!autoFollowRef.current && distance > PIN_THRESHOLD) {
        setShowJump(true)
      }
      lastScrollTopRef.current = cur

      // Lazy upward pagination: scrolled near the top → load the previous page.
      // Read state imperatively (getState) so the handler needn't re-bind.
      if (cur < LOAD_OLDER_THRESHOLD) {
        const st = useAssistantStore.getState()
        if (st.currentChatId && st.hasOlderMessages && !st.isLoadingOlder) {
          prependAnchorRef.current = {
            chatId: st.currentChatId,
            height: viewport.scrollHeight,
            top: cur,
          }
          void st.loadOlderMessages()
        }
      }
    }

    viewport.addEventListener('scroll', onScroll, { passive: true })
    return () => viewport.removeEventListener('scroll', onScroll)
    // hasMessages: the viewport only exists in the transcript branch, so rebind
    // when it mounts after the first message promotes the empty state.
  }, [getViewport, hasMessages])

  useEffect(() => {
    const viewport = getViewport()
    if (!viewport) return
    const inner = viewport.firstElementChild as HTMLElement | null
    if (!inner) return

    const ro = new ResizeObserver(() => {
      if (!autoFollowRef.current) return
      viewport.scrollTop = viewport.scrollHeight - viewport.clientHeight
      lastScrollTopRef.current = viewport.scrollTop
    })
    ro.observe(inner)
    return () => ro.disconnect()
  }, [getViewport, hasMessages])

  // Preserve scroll position when older messages are prepended: shift scrollTop by
  // the added height so the viewport doesn't jump. Runs before paint; the anchor
  // is only set by the scroll-triggered loadOlderMessages above (null otherwise,
  // so streaming/append renders are unaffected).
  useLayoutEffect(() => {
    const anchor = prependAnchorRef.current
    if (!anchor) return
    // Consume the anchor when the load SETTLES (isLoadingOlder false), not on a
    // messageIds change — an empty/overlapping older page leaves messageIds
    // referentially unchanged (useShallow), so keying on it alone would leak the
    // anchor and later apply a stale delta in the same chat.
    if (isLoadingOlder) return
    prependAnchorRef.current = null
    // Stale anchor from a chat we've since left — don't move the new chat's scroll.
    if (anchor.chatId !== currentChatId) return
    const viewport = getViewport()
    if (!viewport) return
    viewport.scrollTop = anchor.top + (viewport.scrollHeight - anchor.height)
    lastScrollTopRef.current = viewport.scrollTop
  }, [messageIds, isLoadingOlder, currentChatId, getViewport])

  useEffect(() => {
    if (messageIds.length > 0 && autoFollowRef.current) {
      scrollToBottom(false)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  // Attachments: one state machine + one dropzone
  // per surface; both composer mounts (landing + docked) share it.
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

  // Fold attachment contents into the request text; the bubble keeps the
  // typed text + chips. Attachments clear on a successful hand-off.
  const buildSendOptions = useCallback(
    (message: string) => {
      const sent = attachments.filter((a) => a.status === 'done')
      if (sent.length === 0) return undefined
      return { apiMessage: foldAttachmentsIntoMessage(message, sent), attachments: sent }
    },
    [attachments]
  )

  const handleSendMessage = useCallback(
    async (message: string) => {
      const options = buildSendOptions(message)
      // sendMessage appends the turn synchronously unless it bailed (e.g.
      // rate-limited) — only a consumed turn clears the attachment tray.
      const before = useAssistantStore.getState().messages.length
      const result = sendMessage(message, options)
      if (useAssistantStore.getState().messages.length > before) {
        clearAttachments()
      }
      await result
    },
    [sendMessage, buildSendOptions, clearAttachments]
  )

  // Send from the centered empty-state composer. Flag the transition so the
  // docked composer that mounts in its place can take focus afterwards — but
  // only when the send is actually accepted. sendMessage adds the messages
  // synchronously; a rate-limited send returns early and adds none, so arming
  // the flag unconditionally could leave it stale and later steal focus.
  const handleSendFromEmpty = useCallback(
    (message: string) => {
      const before = useAssistantStore.getState().messages.length
      const options = buildSendOptions(message)
      const result = sendMessage(message, options)
      if (useAssistantStore.getState().messages.length > before) {
        sentFromEmptyRef.current = true
        clearAttachments()
      }
      return result
    },
    [sendMessage, buildSendOptions, clearAttachments]
  )

  const handleStop = useCallback(() => {
    cancelRun()
  }, [cancelRun])

  const handleSuggestion = useCallback((text: string) => {
    inputRef.current?.setValueAndFocus(text)
  }, [])

  // Delete the chat open in the transcript (header trash). Routes home first —
  // the route effect resets the surface to the landing — then deletes
  // optimistically; the store restores the list row on failure.
  const handleDeleteCurrentChat = useCallback(() => {
    if (!currentChatId) return
    const id = currentChatId
    setDeleteDialogOpen(false)
    router.push('/')
    void deleteChats
      .mutateAsync([id])
      .then(() => {
        track('chat_deleted', { chat_id: id })
        toast.success('Chat deleted')
      })
      .catch((err) =>
        toast.error('Failed to delete chat', {
          description: err instanceof Error ? err.message : undefined,
        })
      )
  }, [currentChatId, deleteChats, router])

  // After the first message promotes the landing into a transcript, the composer
  // remounts at the bottom — restore focus there so typing can continue.
  useEffect(() => {
    if (hasMessages && sentFromEmptyRef.current) {
      sentFromEmptyRef.current = false
      requestAnimationFrame(() => inputRef.current?.focus())
    }
  }, [hasMessages])

  const errorAlert = error ? (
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
  ) : null

  return (
    <ChatStoreProvider store={useAssistantStore as unknown as ChatStoreHook}>
      <div
        className={cn('relative flex h-full flex-col text-foreground', className)}
        data-assistant-chat=""
        data-running={isRunning || undefined}
        data-awaiting={awaitingUserInput || undefined}
      >
        <AttachmentPreviewDialogs
          attachment={previewAttachment}
          onClose={() => setPreviewAttachment(null)}
          onConfirm={updateAttachmentContent}
          onRemove={removeAttachment}
        />
        {/* Header — shell HeadBar (min-h-48/p-12, no border; the panel/rail
            toggles are built in) */}
        <HeadBar
          label={currentChatId ? currentChatTitle || 'Untitled chat' : 'New conversation'}
          actions={
            <>
              {awaitingUserInput && (
                <Badge
                  variant="outline"
                  role="status"
                  aria-live="polite"
                  className={cn(
                    statusBadgeClass.pending,
                    statusBorderClass.pending,
                    'gap-1 text-2xs font-mono px-1.5 py-0 leading-[18px] flex-shrink-0'
                  )}
                >
                  <Pause size={10} strokeWidth={2} aria-hidden="true" />
                  {/* Visually hidden on mobile to free room for the title; still announced. */}
                  <span className="sr-only sm:not-sr-only">Awaiting reply</span>
                </Badge>
              )}
            </>
          }
          right={
            currentChatId ? (
              <Button
                type="button"
                variant="ghost"
                size="icon"
                aria-label="Delete chat"
                title="Delete chat"
                disabled={isRunning}
                onClick={() => setDeleteDialogOpen(true)}
                className="h-7 w-7 flex-shrink-0 text-muted-foreground hover:text-destructive focus-visible:text-destructive [&_svg]:size-3.5"
              >
                <Trash2 strokeWidth={1.5} aria-hidden="true" />
              </Button>
            ) : undefined
          }
        />

        {isEmptyNewChat ? (
          /* New-chat landing: greeting + compact centered composer + starters. */
          <div className="relative flex-1 min-h-0 overflow-y-auto">
            <AssistantEmptyState onSuggestion={handleSuggestion}>
              {/* Chat-box drop target (deliberate deviation from the
                  reference's page-wide zone): dragging over the BOX shows the
                  in-box affordance; drops elsewhere do nothing. */}
              <div {...getRootProps({ className: 'relative' })}>
              <input {...getInputProps()} />
              <ComposerInput
                ref={inputRef}
                onSend={handleSendFromEmpty}
                onStop={handleStop}
                isLoading={isRunning}
                placeholder="Ask anything…"
                rotatingHints={ROTATING_HINTS}
                minHeightPx={48}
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
            </AssistantEmptyState>
            {error && (
              <div className="mx-auto w-full max-w-2xl px-4 pb-6">{errorAlert}</div>
            )}
          </div>
        ) : (
          <>
            {/* Transcript */}
            <div className="relative flex-1 min-w-0 min-h-0">
              <ScrollArea
                ref={scrollAreaRef}
                scrollBarClassName="w-2"
                className={cn(
                  // Full width so the scrollbar rides the panel's right edge; the
                  // transcript itself is centered by the inner wrapper below.
                  'h-full w-full',
                  '[&_[data-radix-scroll-area-viewport]>div]:block!',
                  '[&_[data-radix-scroll-area-viewport]>div]:min-w-0!',
                  '[&_[data-radix-scroll-area-viewport]>div]:max-w-full!'
                )}
              >
                <div
                  className="mx-auto w-full max-w-3xl min-w-0 px-3 sm:px-4 py-3 space-y-3"
                  role="log"
                  aria-label="Assistant transcript"
                  aria-live="polite"
                >
                  {messageIds.length === 0 ? (
                    <TranscriptSkeleton />
                  ) : (
                    messageIds.map((id, index) => (
                      <AssistantMessageRow
                        key={id}
                        id={id}
                        isLast={index === messageIds.length - 1}
                      />
                    ))
                  )}

                  {errorAlert}
                </div>
              </ScrollArea>

              {/* Loading-older spinner as an absolute overlay (outside the scroll
                  content) so it never changes scrollHeight → no jump on prepend. */}
              {isLoadingOlder && (
                <div className="pointer-events-none absolute inset-x-0 top-2 flex justify-center">
                  <span className="rounded-full border border-(--border-default) bg-(--bg-overlay) p-1.5 shadow-md">
                    <Loader2
                      size={14}
                      strokeWidth={1.5}
                      className="motion-safe:animate-spin text-muted-foreground"
                      aria-hidden="true"
                    />
                  </span>
                </div>
              )}

              {showJump && messageIds.length > 0 && (
                <div className="pointer-events-none absolute inset-x-0 bottom-2 flex justify-center">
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
            </div>

            {/* Composer surface — the input's own rounded border frames it.
                The box wrapper is also the drop target (in-box affordance). */}
            <div className="flex-shrink-0 px-3 sm:px-4 py-2">
              <div {...getRootProps({ className: 'relative mx-auto w-full max-w-3xl' })}>
                <input {...getInputProps()} />
                <ComposerInput
                  ref={inputRef}
                  onSend={handleSendMessage}
                  onStop={handleStop}
                  isLoading={isRunning}
                  placeholder="Ask anything…"
                  rotatingHints={ROTATING_HINTS}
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
          </>
        )}

        <AlertDialog open={deleteDialogOpen} onOpenChange={setDeleteDialogOpen}>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>Delete chat?</AlertDialogTitle>
              <AlertDialogDescription>
                This removes “{currentChatTitle || 'Untitled chat'}” and its messages from
                your chats.
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel>Cancel</AlertDialogCancel>
              <AlertDialogAction
                onClick={handleDeleteCurrentChat}
                className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
              >
                Delete
              </AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      </div>
    </ChatStoreProvider>
  )
})

export default AssistantChat
