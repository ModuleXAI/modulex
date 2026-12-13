// Modified for the self-hosted version of ModuleX.
'use client'

import { create } from 'zustand'
import { toast } from 'sonner'
import { assistantAPI, AssistantResumeError, AssistantSendError } from '@/lib/api/assistant'
import { isWorkspaceLimitError } from '@/lib/api/limit-error'
import { handleWorkspaceLimit, notifyRateLimited } from '@/lib/limits/notice'
import { useRateLimitStore } from '@/stores/rate-limit-store'
import { getQueryClient } from '@/lib/query-client'
import type {
  AssistantMessage,
  AssistantChatDetails,
  AssistantSSEEvent,
  AssistantLLMConfig,
  ContentBlock,
  UserInputRequest,
  UserInputRequestContentBlock,
  UserInputResponse,
} from '@/lib/types/assistant'
import type { ComposerSendOptions, ComposerToolCall } from '@/lib/types/composer'
import { foldAttachmentsIntoMessage } from '@/lib/attachments/attachment-types'

/**
 * Assistant chat store.
 *
 * The agentic standard-chat surface. Built on the composer's proven raw-SSE +
 * HITL machinery (stores/composer-store.ts) but stripped of all workflow
 * coupling: no workflow_id / focus / save / revert, no workflow_change /
 * workflow_sync / subagent_start SSE handling, no build steps. Unlike composer
 * it is route-driven (the URL /chat/{id} carries the chat id) so there is no
 * localStorage active-chat restore.
 *
 * It is a SEPARATE Zustand singleton from the composer store so the assistant
 * surface and the builder's composer can coexist without sharing chat/run state.
 *
 * See brief: brief-from-modulex/2026-06-10-assistant-chat.md
 */
interface AssistantStore {
  // Active chat
  currentChatId: string | null
  currentChatTitle: string | null

  // Messages
  messages: AssistantMessage[]

  // Upward (older) message pagination. `messages` holds the latest page on open;
  // older pages are prepended on scroll-to-top. olderCursor is the opaque
  // next_before; hasOlderMessages gates further loads.
  hasOlderMessages: boolean
  olderCursor: string | null
  isLoadingOlder: boolean

  // Running state
  isRunning: boolean
  runId: string | null
  streamingContent: string

  // Active tool calls (internal, during streaming — used to match tool_result
  // to its tool_call for status).
  activeToolCalls: ComposerToolCall[]

  // LLM selection. Shares the org's server-side composer default (composer_llm);
  // the assistant omits `llm` on send when it equals the default and lets the
  // backend apply it. activeRunLLM = the model the current run started with,
  // captured at send so resume rebuilds the same model (resume requires `llm`).
  selectedLLM: AssistantLLMConfig | null
  composerDefaultLLM: AssistantLLMConfig | null
  activeRunLLM: AssistantLLMConfig | null

  // Loading / error
  isLoading: boolean
  error: string | null

  // SSE connection
  eventSource: EventSource | null

  // HITL: mid-turn agent question state.
  awaitingUserInput: boolean
  pendingRequestId: string | null
  submittingUserInput: boolean
  userInputError: { status: number; message: string } | null

  // Actions
  setSelectedLLM: (llm: AssistantLLMConfig | null) => void
  setComposerDefaultLLM: (llm: AssistantLLMConfig | null) => void
  loadChat: (chatId: string) => Promise<void>
  loadOlderMessages: () => Promise<void>
  startNewChat: () => void
  sendMessage: (message: string, options?: ComposerSendOptions) => Promise<void>
  retryLastRun: () => Promise<void>
  cancelRun: () => Promise<void>
  reset: () => void
  cleanup: () => void

  // HITL actions
  handleUserInputRequest: (request: UserInputRequest) => void
  submitUserInputResponse: (response: UserInputResponse) => Promise<void>
  clearUserInputError: () => void

  // Internal
  _handleSSEEvent: (event: AssistantSSEEvent) => void
  _flushChunk: () => void
  _attachReconnectingStream: (
    es: EventSource,
    opts: { chatId: string; runId: string }
  ) => void
  _setError: (error: string | null) => void
}

function isSameLLM(a: AssistantLLMConfig | null, b: AssistantLLMConfig | null): boolean {
  if (!a || !b) return a === b
  return (
    a.integration_name === b.integration_name &&
    a.provider_id === b.provider_id &&
    a.model_id === b.model_id
  )
}

// Monotonic load token. Because the assistant is route-driven (sidebar <Link>
// clicks switch chats on a persistent component), a slow loadChat('A') can
// resolve AFTER the user navigated to 'B'. Every loadChat bumps this and
// re-checks it after each await, so a superseded load can never write stale
// state (messages / SSE / running flags) over the active chat.
let loadSeq = 0

// --- Streaming token throttling --------------------------------------------
// response_chunk deltas arrive faster than the screen can paint. Buffer the text
// and apply it to the messages array at most once per animation frame, so the
// in-flight tail row re-renders ~once/frame instead of once/token (and the
// markdown re-parse it triggers runs ~once/frame). streamingContent — read only
// by cancel/failWithError to preserve partial text — is updated in the same
// flush, so it trails by ≤1 frame (≤~1 token), invisible on a terminal message.
// rAF (not setInterval) is deliberate: it pauses for backgrounded tabs (no point
// painting what nobody sees; the buffer drains on the next non-chunk SSE event,
// the canonical `done` reload, or cleanup).
let pendingChunkText = ''
let chunkFlushHandle: number | null = null

function cancelChunkFlush() {
  if (chunkFlushHandle !== null) {
    if (typeof cancelAnimationFrame !== 'undefined') cancelAnimationFrame(chunkFlushHandle)
    chunkFlushHandle = null
  }
  pendingChunkText = ''
}

// Latest-page size for chat detail and each older page (brief §2: ~30).
const MESSAGES_PAGE_SIZE = 30
// React Query key for a chat's detail snapshot — the hydration-handoff cache that
// React Query owns (and persists). chatId is a UUID, so it needs no org/user
// scoping; logout's localStorage clear purges the persisted blob.
const detailKey = (chatId: string) => ['assistant-chat', chatId] as const

export const useAssistantStore = create<AssistantStore>((set, get) => ({
  // Initial state
  currentChatId: null,
  currentChatTitle: null,
  messages: [],
  hasOlderMessages: false,
  olderCursor: null,
  isLoadingOlder: false,
  isRunning: false,
  runId: null,
  streamingContent: '',
  activeToolCalls: [],
  selectedLLM: null,
  composerDefaultLLM: null,
  activeRunLLM: null,
  isLoading: false,
  error: null,
  eventSource: null,
  awaitingUserInput: false,
  pendingRequestId: null,
  submittingUserInput: false,
  userInputError: null,

  setSelectedLLM: (llm: AssistantLLMConfig | null) => {
    set({ selectedLLM: llm })
  },

  setComposerDefaultLLM: (llm: AssistantLLMConfig | null) => {
    // Pre-select the org default only while the user hasn't chosen anything this session.
    const { selectedLLM } = get()
    set({
      composerDefaultLLM: llm,
      ...(selectedLLM === null ? { selectedLLM: llm } : {}),
    })
  },

  loadChat: async (chatId: string) => {
    // Route-driven: switching chats mid-stream must tear down the prior run's
    // SSE first, or its events would leak into the newly-loaded transcript.
    const seq = ++loadSeq
    const prevChatId = get().currentChatId
    get().cleanup()

    const qc = getQueryClient()
    // Cancel a still-in-flight detail fetch for the chat we're leaving (guardrail:
    // cancel in-flight work on switch).
    if (prevChatId && prevChatId !== chatId) {
      void qc.cancelQueries({ queryKey: detailKey(prevChatId) })
    }

    // Instant switch: paint immediately from the cached/persisted snapshot if we
    // have one, then revalidate below. A never-opened chat shows the skeleton.
    const cached = qc.getQueryData<AssistantChatDetails>(detailKey(chatId))
    if (cached) {
      set({
        currentChatId: cached.id,
        currentChatTitle: cached.title,
        messages: cached.messages,
        hasOlderMessages: cached.messages_page?.has_more ?? false,
        olderCursor: cached.messages_page?.next_before ?? null,
        isLoadingOlder: false,
        isLoading: false,
        error: null,
      })
    } else {
      set({
        isLoading: true,
        error: null,
        hasOlderMessages: false,
        olderCursor: null,
        isLoadingOlder: false,
      })
    }

    try {
      // Revalidate through React Query, which owns the snapshot + its persistence.
      // fetchQuery returns the cached value when fresh (<staleTime) or fetches.
      const chat = await qc.fetchQuery({
        queryKey: detailKey(chatId),
        queryFn: ({ signal }) =>
          assistantAPI.getChat(chatId, { messagesLimit: MESSAGES_PAGE_SIZE, signal }),
        // Always revalidate on open (the instant paint comes from the seed above).
        // A non-zero staleTime would serve a stale snapshot on switch-back to a
        // live chat — whose running_id could be null — and skip the SSE reconnect.
        staleTime: 0,
      })
      // A newer loadChat (or startNewChat) superseded this one while the request
      // was in flight — drop the stale result rather than render the wrong chat.
      if (seq !== loadSeq) return
      set({
        currentChatId: chat.id,
        currentChatTitle: chat.title,
        messages: chat.messages,
        hasOlderMessages: chat.messages_page?.has_more ?? false,
        olderCursor: chat.messages_page?.next_before ?? null,
        isLoading: false,
      })

      // Rehydrate the HITL widget if a question is still open for this chat.
      if (chat.pending_user_input_request) {
        get().handleUserInputRequest(chat.pending_user_input_request)
      }

      // Status-driven reconnect — if a run is live, re-attach to its stream.
      // Not awaited so first paint isn't blocked. is_running is false when the
      // run is paused on an interrupt, which correctly avoids replaying a
      // parked run (the HITL widget is rehydrated above from getChat instead).
      if (chat.running_id) {
        void (async () => {
          const status = await assistantAPI.getStatus(chatId)
          // Bail if a newer chat was loaded during the status round-trip, or the
          // attached EventSource (and its stream) would clobber the active chat.
          if (seq !== loadSeq) return
          if (status.is_running && status.run_status) {
            set({ isRunning: true, runId: status.run_status.run_id })
            const eventSource = assistantAPI.createSSEConnection(chatId, status.run_status.run_id)
            if (eventSource) {
              if (seq !== loadSeq) {
                eventSource.close()
                return
              }
              set({ eventSource })
              eventSource.onmessage = (event) => {
                try {
                  const data = JSON.parse(event.data) as AssistantSSEEvent
                  get()._handleSSEEvent(data)
                } catch (e) {
                  console.error('[Assistant Store] Failed to parse SSE event:', e)
                }
              }
              eventSource.onerror = () => {
                if (seq !== loadSeq) return
                eventSource.close()
                set({ eventSource: null, isRunning: false, runId: null })
              }
            }
          }
        })().catch((e) => console.error('[Assistant Store] reconnect failed:', e))
      }
    } catch (err) {
      if (seq !== loadSeq) return
      set({
        error: err instanceof Error ? err.message : 'Failed to load chat',
        isLoading: false,
        // The chat couldn't load (e.g. deleted → 404). Clear the prior chat's
        // transcript + identity so the surface never shows stale messages under a
        // dead id; the chat view treats this empty-and-error state as "redirect
        // to a fresh chat" (works on direct load AND chat→dead-chat navigation).
        messages: [],
        currentChatId: null,
        currentChatTitle: null,
        hasOlderMessages: false,
        olderCursor: null,
        isLoadingOlder: false,
      })
    }
  },

  loadOlderMessages: async () => {
    const { currentChatId, olderCursor, isLoadingOlder, hasOlderMessages } = get()
    if (!currentChatId || !olderCursor || isLoadingOlder || !hasOlderMessages) return
    // Capture identity: drop the result if the user switches chats mid-fetch
    // (loadChat/startNewChat/sendMessage bump loadSeq).
    const seq = loadSeq
    const chatId = currentChatId
    set({ isLoadingOlder: true })
    try {
      const page = await assistantAPI.getMessages(chatId, {
        before: olderCursor,
        limit: MESSAGES_PAGE_SIZE,
      })
      if (seq !== loadSeq || get().currentChatId !== chatId) return
      set((state) => {
        // Dedup against what we already hold — don't rely solely on BE cursor
        // exclusivity. Prepend the older page (the API returns it ascending).
        const have = new Set(state.messages.map((m) => m.id))
        const fresh = page.messages.filter((m) => !have.has(m.id))
        return {
          messages: [...fresh, ...state.messages],
          hasOlderMessages: page.messages_page.has_more,
          olderCursor: page.messages_page.next_before,
          isLoadingOlder: false,
        }
      })
      // Keep the cached snapshot in sync so re-opening the chat keeps loaded pages.
      getQueryClient().setQueryData<AssistantChatDetails>(detailKey(chatId), (prev) => {
        if (!prev) return prev
        const have = new Set(prev.messages.map((m) => m.id))
        const fresh = page.messages.filter((m) => !have.has(m.id))
        return { ...prev, messages: [...fresh, ...prev.messages], messages_page: page.messages_page }
      })
    } catch (err) {
      if (get().currentChatId === chatId) set({ isLoadingOlder: false })
      console.error('[Assistant Store] Failed to load older messages:', err)
    }
  },

  startNewChat: () => {
    // Supersede any in-flight loadChat so its late result can't repopulate.
    ++loadSeq
    get().cleanup()
    set({
      currentChatId: null,
      currentChatTitle: null,
      messages: [],
      hasOlderMessages: false,
      olderCursor: null,
      isLoadingOlder: false,
      activeRunLLM: null,
      error: null,
    })
  },

  sendMessage: async (message: string, options?: ComposerSendOptions) => {
    // Supersede any in-flight loadChat so its late result can't overwrite the
    // turn we're about to start.
    ++loadSeq
    const { currentChatId, selectedLLM, composerDefaultLLM, cleanup } = get()

    // Honor an active rate-limit window — refuse to start a new run until it elapses.
    const rateLimited = useRateLimitStore.getState().remainingSeconds()
    if (rateLimited > 0) {
      notifyRateLimited(rateLimited)
      return
    }

    // The effective model for this run. When it equals the org default we omit
    // `llm` and let the backend apply composer_llm; a session override is sent
    // explicitly. Either way capture it so resume rebuilds the same model.
    const effectiveLLM = selectedLLM ?? composerDefaultLLM
    const llmOverride =
      selectedLLM && !isSameLLM(selectedLLM, composerDefaultLLM) ? selectedLLM : null
    set({ activeRunLLM: effectiveLLM })

    // Close any existing connection.
    cleanup()

    // The bubble shows the typed text + chips; the request carries the folded
    // apiMessage (attachment contents inlined).
    const userMessage: AssistantMessage = {
      id: `user-${Date.now()}`,
      role: 'human',
      content: [{ type: 'text', text: message }],
      ...(options?.attachments?.length ? { attachments: options.attachments } : {}),
      created_at: new Date().toISOString(),
    }
    const assistantMessage: AssistantMessage = {
      id: `assistant-${Date.now()}`,
      role: 'ai',
      content: [],
      running_status: 'running',
      created_at: new Date().toISOString(),
    }

    set((state) => ({
      messages: [...state.messages, userMessage, assistantMessage],
      isRunning: true,
      streamingContent: '',
      activeToolCalls: [],
      error: null,
    }))

    try {
      const response = await assistantAPI.sendMessage({
        chat_id: currentChatId || undefined,
        message: options?.apiMessage ?? message,
        ...(llmOverride ? { llm: llmOverride } : {}),
      })

      const isNewChat = !currentChatId
      set({ currentChatId: response.chat_id, runId: response.run_id })

      // Surface the new chat in the React-Query-owned list. The store is
      // React-Query-free, so it signals via a DOM event; a mounted listener
      // (useAssistantChatsSync) invalidates the list query.
      if (isNewChat) {
        window.dispatchEvent(new CustomEvent('assistant-chats-changed'))
      }

      const eventSource = assistantAPI.createSSEConnection(response.chat_id, response.run_id)
      if (!eventSource) {
        throw new Error('Failed to create SSE connection')
      }
      set({ eventSource })

      // Reconnect-capable SSE wiring. The backend keeps long runs alive with
      // heartbeats, so a transport drop is usually a transient blip, not a real
      // failure — retry the same run with backoff before declaring "Run failed".
      // Replayed tool_call/tool_result events are de-duplicated in _handleSSEEvent.
      const sseChatId = response.chat_id
      const sseRunId = response.run_id
      const MAX_SSE_RECONNECTS = 3
      let sseReconnects = 0

      const failWithError = (text: string) => {
        set((state) => {
          const updatedMessages = [...state.messages]
          const lastIndex = updatedMessages.length - 1
          const lastMessage = updatedMessages[lastIndex]
          if (lastMessage?.role === 'ai' && lastMessage.running_status === 'running') {
            updatedMessages[lastIndex] = {
              ...lastMessage,
              running_status: 'error',
              content: [{ type: 'text', text }],
            }
          }
          return { eventSource: null, isRunning: false, runId: null, messages: updatedMessages }
        })
      }

      const attachHandlers = (es: EventSource) => {
        es.onmessage = (event) => {
          sseReconnects = 0 // a delivered event means the stream is healthy again
          try {
            const data = JSON.parse(event.data) as AssistantSSEEvent
            get()._handleSSEEvent(data)
          } catch (e) {
            console.error('[Assistant Store] Failed to parse SSE event:', e)
          }
        }

        es.onerror = (error) => {
          // Expected close: a terminal handler already cleared eventSource/
          // isRunning — ignore. Also covers the paused-on-HITL state.
          const currentState = get()
          if (!currentState.eventSource || !currentState.isRunning) {
            return
          }

          es.close()

          if (sseReconnects < MAX_SSE_RECONNECTS) {
            sseReconnects++
            const delay = 1000 * 2 ** (sseReconnects - 1) // 1s, 2s, 4s
            setTimeout(() => {
              if (!get().isRunning || get().runId !== sseRunId) return
              const reEs = assistantAPI.createSSEConnection(sseChatId, sseRunId)
              if (!reEs) {
                failWithError(get().streamingContent || 'Connection lost')
                return
              }
              set({ eventSource: reEs })
              attachHandlers(reEs)
            }, delay)
            return
          }

          console.error('[Assistant Store] SSE error (retries exhausted) — reconciling:', error)
          // No terminal `done`/`error` arrived (a spurious proxy/Redis cut). The
          // run most likely finished on the backend, so refetch the canonical
          // transcript before painting "Run failed": adopt it if the run is no
          // longer running; only fail if it's still live or the refetch throws.
          void (async () => {
            if (!get().isRunning || get().runId !== sseRunId) return
            try {
              const chat = await assistantAPI.getChat(sseChatId, { messagesLimit: MESSAGES_PAGE_SIZE })
              if (get().runId !== sseRunId) return
              const last = chat.messages[chat.messages.length - 1]
              const stillRunning = last?.role === 'ai' && last.running_status === 'running'
              if (!stillRunning) {
                set({
                  messages: chat.messages,
                  isRunning: false,
                  runId: null,
                  eventSource: null,
                  streamingContent: '',
                  activeToolCalls: [],
                })
                return
              }
            } catch (e) {
              console.error('[Assistant Store] reconcile after bare close failed:', e)
            }
            failWithError(get().streamingContent || 'Connection lost')
          })()
        }
      }

      attachHandlers(eventSource)
    } catch (err) {
      // 409: a run is in flight or the chat has a pending HITL question — don't
      // paint a failed turn; rehydrate the canonical transcript (which surfaces
      // the open question) and tell the user to answer it first.
      if (err instanceof AssistantSendError && err.status === 409) {
        toast.error('This chat has a pending question — answer it first, then try again.')
        if (currentChatId) {
          await get().loadChat(currentChatId)
        } else {
          set((state) => ({ messages: state.messages.slice(0, -2) }))
        }
        set({ isRunning: false, error: null })
        return
      }

      // Run-admission denial (403/429): no runId/eventSource was assigned
      // yet. Mirror the 409 cleanup — drop the optimistic turn, reset run state,
      // and show the CTA instead of a failed bubble.
      if (isWorkspaceLimitError(err)) {
        set((state) => ({ messages: state.messages.slice(0, -2) }))
        set({ isRunning: false, runId: null, error: null })
        handleWorkspaceLimit(err)
        return
      }

      set((state) => {
        const updatedMessages = [...state.messages]
        const lastIndex = updatedMessages.length - 1
        const lastMessage = updatedMessages[lastIndex]
        if (lastMessage?.role === 'ai' && lastMessage.running_status === 'running') {
          updatedMessages[lastIndex] = {
            ...lastMessage,
            running_status: 'error',
            content: [
              { type: 'text', text: err instanceof Error ? err.message : 'Failed to send message' },
            ],
          }
        }
        return {
          error: err instanceof Error ? err.message : 'Failed to send message',
          isRunning: false,
          messages: updatedMessages,
        }
      })
    }
  },

  // Re-attempt the last turn after a (typically transient) failure. Drops the
  // failed turn — the trailing user message and its errored AI reply — then
  // re-sends the same prompt via sendMessage, which re-appends them cleanly.
  retryLastRun: async () => {
    const { messages, isRunning } = get()
    if (isRunning) return
    let lastHumanIdx = -1
    for (let i = messages.length - 1; i >= 0; i--) {
      if (messages[i].role === 'human') {
        lastHumanIdx = i
        break
      }
    }
    if (lastHumanIdx === -1) return
    const lastHuman = messages[lastHumanIdx]
    const text = lastHuman.content
      .map((b) => (b.type === 'text' ? b.text : ''))
      .join('')
      .trim()
    // Re-fold the turn's attachments so a retry resends the same payload
    // (the bubble text alone would silently drop attached content).
    const attachments = lastHuman.attachments ?? []
    const apiMessage = foldAttachmentsIntoMessage(text, attachments)
    if (!apiMessage.trim()) return
    set({ messages: messages.slice(0, lastHumanIdx), error: null })
    await get().sendMessage(
      text,
      attachments.length ? { apiMessage, attachments } : undefined
    )
  },

  cancelRun: async () => {
    const { currentChatId, eventSource } = get()
    if (eventSource) {
      eventSource.close()
    }
    // Drain buffered streaming text first so the cancelled message keeps the full
    // partial response (and any pending frame is cancelled).
    get()._flushChunk()
    if (currentChatId) {
      try {
        await assistantAPI.cancel(currentChatId)
      } catch (err) {
        console.error('[Assistant Store] Failed to cancel run:', err)
      }
    }
    set((state) => {
      const updatedMessages = [...state.messages]
      const lastIndex = updatedMessages.length - 1
      const lastMessage = updatedMessages[lastIndex]
      if (lastMessage?.role === 'ai' && lastMessage.running_status === 'running') {
        updatedMessages[lastIndex] = {
          ...lastMessage,
          running_status: 'cancelled',
          content: [{ type: 'text', text: state.streamingContent + '\n\n*Cancelled by user*' }],
        }
      }
      return {
        eventSource: null,
        isRunning: false,
        runId: null,
        activeToolCalls: [],
        messages: updatedMessages,
      }
    })
  },

  reset: () => {
    get().cleanup()
    set({
      currentChatId: null,
      currentChatTitle: null,
      messages: [],
      hasOlderMessages: false,
      olderCursor: null,
      isLoadingOlder: false,
      isRunning: false,
      runId: null,
      streamingContent: '',
      activeToolCalls: [],
      isLoading: false,
      selectedLLM: null,
      // Org change → reload the new org's default; clear any in-flight run model.
      composerDefaultLLM: null,
      activeRunLLM: null,
      error: null,
      awaitingUserInput: false,
      pendingRequestId: null,
      submittingUserInput: false,
      userInputError: null,
    })
  },

  cleanup: () => {
    const { eventSource } = get()
    if (eventSource) {
      eventSource.close()
    }
    // Abandon any buffered streaming text — the in-flight run is being torn down
    // (chat switch / new chat / reset) and its messages are about to be replaced.
    cancelChunkFlush()
    set({
      eventSource: null,
      isRunning: false,
      runId: null,
      activeToolCalls: [],
      awaitingUserInput: false,
      pendingRequestId: null,
      submittingUserInput: false,
      userInputError: null,
    })
  },

  handleUserInputRequest: (request: UserInputRequest) => {
    set((state) => {
      const updatedMessages = [...state.messages]
      const lastIdx = updatedMessages.length - 1
      const lastMessage = updatedMessages[lastIdx]

      // Idempotency: don't re-append a block we already have for this request_id
      // (duplicate SSE delivery, or rehydration after loadChat already saw it).
      const alreadyHasBlock =
        lastMessage?.role === 'ai' &&
        lastMessage.content.some(
          (b) => b.type === 'user_input_request' && b.request.request_id === request.request_id
        )
      if (alreadyHasBlock) {
        return {
          isRunning: false,
          awaitingUserInput: true,
          pendingRequestId: request.request_id,
          userInputError: null,
        }
      }

      const requestBlock: UserInputRequestContentBlock = {
        type: 'user_input_request',
        request,
        answered: false,
      }

      if (!lastMessage || lastMessage.role !== 'ai') {
        // Rare race: the event arrived before an AI message frame existed.
        updatedMessages.push({
          id: `synth-${request.request_id}`,
          role: 'ai',
          content: [requestBlock],
          running_status: 'running',
          created_at: new Date().toISOString(),
        })
      } else {
        updatedMessages[lastIdx] = {
          ...lastMessage,
          content: [...lastMessage.content, requestBlock],
        }
      }

      return {
        messages: updatedMessages,
        // Paused waiting for the user — stop the streaming spinner. The SSE stays
        // open (backend keeps it alive with heartbeats) so the post-answer stream
        // still flows.
        isRunning: false,
        awaitingUserInput: true,
        pendingRequestId: request.request_id,
        userInputError: null,
      }
    })
  },

  submitUserInputResponse: async (response: UserInputResponse) => {
    const {
      currentChatId,
      pendingRequestId,
      activeRunLLM,
      selectedLLM,
      eventSource: oldEventSource,
    } = get()
    if (!currentChatId || !pendingRequestId) {
      set({ userInputError: { status: 0, message: 'Missing chat or pending request id' } })
      return
    }
    // Resume must rebuild the SAME model the chat started with — prefer the
    // captured run LLM; fall back to the live selection (e.g. after a reload).
    const resumeLLM = activeRunLLM ?? selectedLLM
    if (!resumeLLM) {
      set({ userInputError: { status: 0, message: 'No LLM selected for this run' } })
      return
    }

    set({ submittingUserInput: true, userInputError: null })

    try {
      const resumeResp = await assistantAPI.resumeAssistant(currentChatId, {
        request_id: pendingRequestId,
        response,
        llm: resumeLLM,
      })

      // Resume = fresh run_id (LangGraph resume = new SSE channel). Close the old
      // EventSource and open a new one on the new run_id.
      if (oldEventSource) {
        oldEventSource.close()
      }

      const newEventSource = assistantAPI.createSSEConnection(currentChatId, resumeResp.run_id)
      if (!newEventSource) {
        set({
          submittingUserInput: false,
          userInputError: {
            status: 0,
            message: 'Resume succeeded but FE could not open the new SSE channel',
          },
        })
        return
      }

      // Reconnect-capable wiring (shared with sendMessage / run_resumed). A
      // transient onerror on the resumed channel must retry the run, not flip
      // the turn to "done" — otherwise the stream looks finished while the
      // backend keeps streaming.
      get()._attachReconnectingStream(newEventSource, {
        chatId: currentChatId,
        runId: resumeResp.run_id,
      })

      set((state) => {
        const updatedMessages = [...state.messages]
        const lastIdx = updatedMessages.length - 1
        const lastMessage = updatedMessages[lastIdx]

        if (lastMessage?.role === 'ai') {
          const updatedContent: ContentBlock[] = lastMessage.content.map((block) =>
            block.type === 'user_input_request' && block.request.request_id === pendingRequestId
              ? { ...block, answered: true }
              : block
          )
          updatedContent.push({
            type: 'user_input_response',
            response,
            request_id: pendingRequestId,
          })
          updatedMessages[lastIdx] = { ...lastMessage, content: updatedContent }
        }

        return {
          messages: updatedMessages,
          eventSource: newEventSource,
          runId: resumeResp.run_id,
          isRunning: true,
          awaitingUserInput: false,
          pendingRequestId: null,
          submittingUserInput: false,
        }
      })
    } catch (err) {
      const isResumeErr = err instanceof AssistantResumeError
      const status = isResumeErr ? err.status : 0
      const message = isResumeErr
        ? err.detail || err.message
        : err instanceof Error
          ? err.message
          : 'Resume failed'

      // 410 = the question is no longer active on the backend — unlock the input
      // so the user can move on. The widget keeps pendingRequestId for its stale
      // banner.
      const isExpired = status === 410
      set({
        submittingUserInput: false,
        userInputError: { status, message },
        ...(isExpired ? { awaitingUserInput: false } : {}),
      })
    }
  },

  clearUserInputError: () => {
    set({ userInputError: null })
  },

  // Reconnect-capable SSE wiring shared by every post-resume channel swap
  // (submitUserInputResponse + the run_resumed auto-resume). Mirrors the
  // initial-send wiring in sendMessage: the backend keeps long runs alive with
  // heartbeats, so a transport drop is usually a transient blip — retry the
  // same run with backoff (1s/2s/4s) before declaring the turn failed. Without
  // this, a single onerror on a resumed channel flips isRunning→false while the
  // backend keeps streaming, so the turn looks finished until a reload reattaches.
  _attachReconnectingStream: (es, { chatId, runId }) => {
    const MAX_SSE_RECONNECTS = 3
    let sseReconnects = 0

    const failWithError = (text: string) => {
      set((state) => {
        const updatedMessages = [...state.messages]
        const lastIndex = updatedMessages.length - 1
        const lastMessage = updatedMessages[lastIndex]
        if (lastMessage?.role === 'ai' && lastMessage.running_status === 'running') {
          updatedMessages[lastIndex] = {
            ...lastMessage,
            running_status: 'error',
            content: [{ type: 'text', text }],
          }
        }
        return { eventSource: null, isRunning: false, runId: null, messages: updatedMessages }
      })
    }

    const attach = (conn: EventSource) => {
      conn.onmessage = (event) => {
        sseReconnects = 0 // a delivered event means the stream is healthy again
        try {
          const data = JSON.parse(event.data) as AssistantSSEEvent
          get()._handleSSEEvent(data)
        } catch (e) {
          console.error('[Assistant Store] Failed to parse resume SSE event:', e)
        }
      }

      conn.onerror = (error) => {
        // Expected close: a terminal handler already cleared eventSource/
        // isRunning — ignore. Also covers the paused-on-HITL state.
        const currentState = get()
        if (!currentState.eventSource || !currentState.isRunning) {
          return
        }

        conn.close()

        if (sseReconnects < MAX_SSE_RECONNECTS) {
          sseReconnects++
          const delay = 1000 * 2 ** (sseReconnects - 1) // 1s, 2s, 4s
          setTimeout(() => {
            // Bail if the run ended or the user moved to another run meanwhile.
            if (!get().isRunning || get().runId !== runId) return
            const reEs = assistantAPI.createSSEConnection(chatId, runId)
            if (!reEs) {
              failWithError(get().streamingContent || 'Connection lost')
              return
            }
            set({ eventSource: reEs })
            attach(reEs)
          }, delay)
          return
        }

        console.error('[Assistant Store] Resume SSE error (retries exhausted):', error)
        failWithError(get().streamingContent || 'Connection lost')
      }
    }

    attach(es)
  },

  // Apply the buffered streaming text to the in-flight (running AI tail) message.
  // The running-tail guard makes this a safe no-op after any terminal transition
  // (done/error/cancelled/interrupted/failWithError flip the status first), so a
  // queued flush can never re-append to a finished message. Updates
  // streamingContent in the same set so cancel/failWithError keep the partial text.
  _flushChunk: () => {
    if (chunkFlushHandle !== null) {
      if (typeof cancelAnimationFrame !== 'undefined') cancelAnimationFrame(chunkFlushHandle)
      chunkFlushHandle = null
    }
    const text = pendingChunkText
    pendingChunkText = ''
    if (!text) return
    set((state) => {
      const lastIndex = state.messages.length - 1
      const lastMessage = state.messages[lastIndex]
      if (lastMessage?.role === 'ai' && lastMessage.running_status === 'running') {
        const content = [...lastMessage.content]
        const lastBlock = content[content.length - 1]
        if (lastBlock?.type === 'text') {
          content[content.length - 1] = { ...lastBlock, text: lastBlock.text + text }
        } else {
          content.push({ type: 'text', text })
        }
        return {
          messages: [...state.messages.slice(0, lastIndex), { ...lastMessage, content }],
          streamingContent: state.streamingContent + text,
        }
      }
      return state
    })
  },

  _handleSSEEvent: (event: AssistantSSEEvent) => {
    // Drain any buffered streaming text BEFORE a non-chunk event mutates the
    // in-flight message — keeps block order correct (e.g. text precedes a
    // following tool_call) and ensures terminals see the complete streamed text.
    if (event.type !== 'response_chunk') {
      get()._flushChunk()
    }

    switch (event.type) {
      case 'heartbeat':
        // Backend keep-alive during inter-event gaps. Pure no-op.
        break

      case 'metadata':
        // Run seed. The assistant has no build-step UI — nothing to do.
        break

      case 'guidance':
        // Optional soft nudge after repeated failures (brief §3). Not surfaced
        // in v1 — explicit no-op so the frame doesn't fall through silently.
        break

      case 'tool_call': {
        const toolCallId = event.data.tool_call_id || `${event.data.tool}-${Date.now()}`
        const newToolCall: ComposerToolCall = {
          id: toolCallId,
          tool: event.data.tool,
          input: event.data.input,
          status: 'running',
          timestamp: event.data.timestamp,
        }

        set((state) => {
          const lastIndex = state.messages.length - 1
          const lastMessage = state.messages[lastIndex]

          // Dedup: a history replay can re-deliver this tool_call.
          const isDuplicate =
            lastMessage?.role === 'ai' &&
            lastMessage.content.some(
              (b) => b.type === 'tool_call' && b.tool_call_id === toolCallId
            )
          if (isDuplicate) {
            return state
          }

          if (lastMessage?.role === 'ai') {
            const updatedMessages = [
              ...state.messages.slice(0, lastIndex),
              {
                ...lastMessage,
                content: [
                  ...lastMessage.content,
                  {
                    type: 'tool_call' as const,
                    tool: event.data.tool,
                    input: event.data.input,
                    timestamp: event.data.timestamp,
                    tool_call_id: toolCallId,
                  },
                ],
              },
            ]
            return {
              messages: updatedMessages,
              activeToolCalls: [...state.activeToolCalls, newToolCall],
            }
          }
          return { activeToolCalls: [...state.activeToolCalls, newToolCall] }
        })
        break
      }

      case 'tool_result': {
        const toolCallId = event.data.tool_call_id || ''

        set((state) => {
          // Dedup: skip if this tool_result was already recorded (history replay).
          const lastDupIdx = state.messages.length - 1
          const lastDupMsg = state.messages[lastDupIdx]
          if (
            toolCallId &&
            lastDupMsg?.role === 'ai' &&
            lastDupMsg.content.some(
              (b) => b.type === 'tool_result' && b.tool_call_id === toolCallId
            )
          ) {
            return state
          }

          // Mark the matching running tool call completed/error.
          const toolCalls = [...state.activeToolCalls]
          const toolIndex = toolCalls.findLastIndex(
            (tc) => tc.tool === event.data.tool && tc.status === 'running'
          )
          if (toolIndex !== -1) {
            const output = event.data.output as Record<string, unknown>
            toolCalls[toolIndex] = {
              ...toolCalls[toolIndex],
              status:
                (output?.status as string) === 'error' ? 'error' : 'completed',
              output,
            }
          }

          const lastIndex = state.messages.length - 1
          const lastMessage = state.messages[lastIndex]
          if (lastMessage?.role === 'ai') {
            const updatedMessages = [
              ...state.messages.slice(0, lastIndex),
              {
                ...lastMessage,
                content: [
                  ...lastMessage.content,
                  {
                    type: 'tool_result' as const,
                    tool: event.data.tool,
                    output: event.data.output as Record<string, unknown>,
                    timestamp: event.data.timestamp,
                    tool_call_id: toolCallId,
                  },
                ],
              },
            ]
            return { messages: updatedMessages, activeToolCalls: toolCalls }
          }
          return { activeToolCalls: toolCalls }
        })
        break
      }

      case 'response_chunk': {
        const chunk = event.data.chunk
        let textToAdd = ''
        if (typeof chunk === 'string') {
          textToAdd = chunk
        } else if (Array.isArray(chunk)) {
          textToAdd = chunk
            .filter((part) => part.type === 'text' && part.text)
            .map((part) => part.text)
            .join('')
        }

        if (textToAdd) {
          // Buffer the delta and apply it on the next animation frame (see
          // _flushChunk) so the in-flight tail row re-renders ~once/frame instead
          // of once/token. A missing rAF (SSR/test) just defers to the next
          // non-chunk event's top-of-handler flush.
          pendingChunkText += textToAdd
          if (chunkFlushHandle === null && typeof requestAnimationFrame !== 'undefined') {
            chunkFlushHandle = requestAnimationFrame(() => get()._flushChunk())
          }
        }
        break
      }

      case 'user_input_request':
        // HITL: agent paused mid-turn to ask a question.
        get().handleUserInputRequest(event.data)
        break

      case 'done': {
        const { eventSource, currentChatId } = get()
        if (eventSource) {
          eventSource.close()
        }

        // A failed run can terminate via `done` carrying error:true (in addition
        // to, or instead of, the `error` event). Treat it as a failure — mark the
        // turn errored with its error_code and skip the success reload below. A
        // successful run sends error:false/absent + error_code:null (unchanged path).
        if (event.data.error === true) {
          const errorText =
            (typeof event.data.error_message === 'string' && event.data.error_message) || 'Run failed'
          const errorCode = event.data.error_code ?? null
          set((state) => {
            const updatedMessages = [...state.messages]
            const lastIndex = updatedMessages.length - 1
            const lastMessage = updatedMessages[lastIndex]
            if (lastMessage?.role === 'ai' && lastMessage.running_status === 'running') {
              updatedMessages[lastIndex] = {
                ...lastMessage,
                running_status: 'error',
                content: [{ type: 'text', text: errorText }],
                error_code: errorCode,
              }
            }
            return {
              eventSource: null,
              isRunning: false,
              runId: null,
              activeToolCalls: [],
              streamingContent: '',
              messages: updatedMessages,
              error: errorText,
            }
          })
          break
        }

        set((state) => {
          const updatedMessages = [...state.messages]
          const lastMessage = updatedMessages[updatedMessages.length - 1]
          if (lastMessage?.role === 'ai' && lastMessage.running_status === 'running') {
            updatedMessages[updatedMessages.length - 1] = {
              ...lastMessage,
              running_status: 'completed',
            }
          }
          return {
            eventSource: null,
            isRunning: false,
            runId: null,
            activeToolCalls: [],
            streamingContent: '',
            messages: updatedMessages,
          }
        })

        // Reload the canonical, correctly-ordered head (latest page) from the API
        // and reconcile with any older pages the user scrolled up to load.
        if (currentChatId) {
          assistantAPI
            .getChat(currentChatId, { messagesLimit: MESSAGES_PAGE_SIZE })
            .then((chat) => {
              // Drop the result if the user navigated to another chat (or a new
              // one) during the reload — otherwise this splats the finished
              // chat's transcript onto the now-visible one.
              if (get().currentChatId !== currentChatId) return
              // Preserve messages older than the canonical head (loaded pages, or
              // anything that fell out of the latest-N window), then append the
              // head. Both are ascending by created_at, so the result stays ordered.
              set((state) => {
                // Reconcile by STABLE id, not created_at: drop anything the
                // canonical head re-supplies, plus optimistic temp rows
                // (user-/assistant-/synth-). This is tie-safe (duplicate
                // timestamps) and clock-skew-safe (optimistic client timestamps),
                // while keeping any older pages the user scrolled up to load.
                const headIds = new Set(chat.messages.map((m) => m.id))
                const older = state.messages.filter(
                  (m) => !headIds.has(m.id) && !/^(user|assistant|synth)-/.test(m.id)
                )
                const hadOlder = older.length > 0
                return {
                  messages: [...older, ...chat.messages],
                  currentChatTitle: chat.title,
                  // If older pages remain loaded, keep their cursor; otherwise adopt
                  // the head's pagination (whether older-than-head still exists).
                  hasOlderMessages: hadOlder
                    ? state.hasOlderMessages
                    : (chat.messages_page?.has_more ?? false),
                  olderCursor: hadOlder
                    ? state.olderCursor
                    : (chat.messages_page?.next_before ?? null),
                }
              })
              // Mirror the merged transcript into the cache so re-opening the chat
              // keeps the loaded pages (cache == working copy for this chat).
              const s = get()
              if (s.currentChatId !== currentChatId) return
              getQueryClient().setQueryData<AssistantChatDetails>(detailKey(currentChatId), {
                id: chat.id,
                title: chat.title,
                running_id: chat.running_id,
                pending_user_input_request: chat.pending_user_input_request ?? null,
                created_at: chat.created_at,
                updated_at: chat.updated_at,
                messages: s.messages,
                messages_page: { has_more: s.hasOlderMessages, next_before: s.olderCursor },
              })
            })
            .catch((err) => {
              console.error('[Assistant Store] Failed to reload chat after done:', err)
            })
        }

        break
      }

      case 'error': {
        // (open question #1 on the exact event shape — detected defensively).
        const errorText = event.message
        const errorCode = event.error_code ?? null
        set((state) => {
          const updatedMessages = [...state.messages]
          const lastIndex = updatedMessages.length - 1
          const lastMessage = updatedMessages[lastIndex]
          if (lastMessage?.role === 'ai' && lastMessage.running_status === 'running') {
            updatedMessages[lastIndex] = {
              ...lastMessage,
              running_status: 'error',
              content: [{ type: 'text', text: errorText }],
              error_code: errorCode,
            }
          }
          return { messages: updatedMessages, isRunning: false, runId: null, error: errorText }
        })
        const { eventSource: es } = get()
        if (es) {
          es.close()
          set({ eventSource: null })
        }
        break
      }

      case 'cancelled': {
        set((state) => {
          const updatedMessages = [...state.messages]
          const lastIndex = updatedMessages.length - 1
          const lastMessage = updatedMessages[lastIndex]
          if (lastMessage?.role === 'ai' && lastMessage.running_status === 'running') {
            updatedMessages[lastIndex] = {
              ...lastMessage,
              running_status: 'cancelled',
              content: [{ type: 'text', text: `Cancelled: ${event.reason}` }],
            }
          }
          return { messages: updatedMessages, isRunning: false, runId: null }
        })
        const { eventSource: esc } = get()
        if (esc) {
          esc.close()
          set({ eventSource: null })
        }
        break
      }

      case 'interrupted': {
        // History-only terminal (reconnect replay only). Clean close — keep any
        // rehydrated HITL widget, never paint "Run failed".
        const { eventSource: esIntr } = get()
        if (esIntr) {
          esIntr.close()
        }
        set({ eventSource: null, isRunning: false, runId: null })
        break
      }

      case 'run_resumed': {
        // Backend auto-resume signal — fires when the OAuth callback completes a
        // credential question server-side and emits run_resumed on the OLD run's
        // channel. Swap to the new run_id's channel so post-resume agent output
        // reaches us. THE central repoint vs composer: createSSEConnection here
        // targets the ASSISTANT listen URL.
        const newRunId = event.new_run_id
        const { currentChatId, pendingRequestId: priorRequestId, eventSource: oldES } = get()

        if (!currentChatId) {
          console.error('[Assistant Store] run_resumed without currentChatId')
          break
        }
        if (oldES) {
          oldES.close()
        }

        const newES = assistantAPI.createSSEConnection(currentChatId, newRunId)
        if (!newES) {
          console.error('[Assistant Store] run_resumed: failed to open SSE on new run_id')
          set({ eventSource: null, isRunning: false, runId: null })
          break
        }

        // Same reconnect-capable wiring as the manual resume above — a transient
        // drop on the post-auto-resume channel retries instead of ending the turn.
        get()._attachReconnectingStream(newES, {
          chatId: currentChatId,
          runId: newRunId,
        })

        set((state) => {
          const updatedMessages = [...state.messages]
          const lastIdx = updatedMessages.length - 1
          const lastMessage = updatedMessages[lastIdx]
          if (lastMessage?.role === 'ai' && priorRequestId) {
            const updatedContent: ContentBlock[] = lastMessage.content.map((block) =>
              block.type === 'user_input_request' &&
              block.request.request_id === priorRequestId
                ? { ...block, answered: true }
                : block
            )
            updatedMessages[lastIdx] = { ...lastMessage, content: updatedContent }
          }
          return {
            messages: updatedMessages,
            eventSource: newES,
            runId: newRunId,
            isRunning: true,
            awaitingUserInput: false,
            pendingRequestId: null,
            submittingUserInput: false,
          }
        })
        break
      }
    }
  },

  _setError: (error: string | null) => {
    set({ error })
  },
}))

// Reset the store's live state on organization change — the chat list + LLM
// default are org-scoped. The React-Query-owned snapshots (assistant-chats list +
// every assistant-chat detail, including the persisted blob) are evicted by the
// single org-switch authority, purgeOrgScopedQueries() in lib/query-client, wired
// once from the QueryProvider — not here, so the cache is purged in exactly one place.
if (typeof window !== 'undefined') {
  window.addEventListener('organization-changed', () => {
    useAssistantStore.getState().reset()
  })
}
