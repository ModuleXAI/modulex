// Modified for the self-hosted version of ModuleX.
'use client'

import { create } from 'zustand'
import { toast } from 'sonner'
import { composerAPI, ComposerResumeError, ComposerSendError } from '@/lib/api/composer'
import { isWorkspaceLimitError } from '@/lib/api/limit-error'
import { handleWorkspaceLimit, notifyRateLimited } from '@/lib/limits/notice'
import { useRateLimitStore } from '@/stores/rate-limit-store'
import { socketClient, EMIT_EVENTS } from '@/lib/websocket'
import type {
  ComposerMessage,
  ComposerChatSummary,
  ComposerSendOptions,
  WorkflowChangeAction,
  BuildStep,
  DEFAULT_BUILD_STEPS,
  ComposerSSEEvent,
  ComposerToolCall,
  ComposerLLMConfig,
  ContentBlock,
  UserInputRequest,
  UserInputRequestContentBlock,
  UserInputResponse,
} from '@/lib/types/composer'
import { foldAttachmentsIntoMessage } from '@/lib/attachments/attachment-types'
import type { WorkflowSchema } from '@/lib/api/workflows'
import type { JoinedEvent, WorkflowExternalSyncEvent } from '@/lib/websocket'
import { useWorkflowSyncStore } from '@/stores/workflow-sync-store'
import { diagnosticsFromPayload } from '@/lib/workflow/container-diagnostics'
import {
  getComposerActiveChat,
  setComposerActiveChat,
  clearComposerActiveChat,
  type ComposerActiveChatStorage,
} from '@/lib/utils/storage'

interface ComposerStore {
  // Workflow context — the workflow the user is currently *viewing* in the
  // builder (or null if outside one). This is the default focus target for
  // brand-new chats, but does NOT change the focus of existing chats.
  workflowId: string | null

  // Active chat
  currentChatId: string | null
  currentChatTitle: string | null
  // Track B: focused workflow of the currently-loaded chat. null = unfocused.
  // Source of truth = ComposerChatDetails.workflow_id from the last loadChat /
  // sendMessage response. The builder's `workflowId` above is independent.
  currentChatWorkflowId: string | null
  // Track B: every workflow the currently-loaded chat has touched. Multi-
  // workflow UI keys off this; the smoke tier just stores it.
  currentChatTouchedWorkflowIds: string[]

  // Authenticated user id (Clerk). Provided by the chat shell so the store
  // can read/write per-(org, user) localStorage without itself depending on
  // the Clerk hook. May be null briefly during sign-in / sign-out windows.
  userId: string | null

  // Chat-list pagination cursor returned by GET /composer/chats. Null = end
  // of list. Used by the "Show more" affordance in the chat selector.
  chatHistoryNextCursor: string | null
  isLoadingMoreHistory: boolean

  // Messages
  messages: ComposerMessage[]

  // Running state
  isRunning: boolean
  runId: string | null
  streamingContent: string

  // Build steps
  buildSteps: BuildStep[]

  // Active tool calls (during streaming)
  activeToolCalls: ComposerToolCall[]

  // Pending changes
  hasPendingChanges: boolean
  pendingChanges: WorkflowChangeAction[]

  // Chat history
  chatHistory: ComposerChatSummary[]
  isLoadingHistory: boolean
  // Loaded once per (org, user). Composer chats are user-scoped, so workflow
  // switches reuse this list instead of re-fetching it (which flashed the
  // dropdown "loading…" for no reason). Reset on user change / reset().
  chatHistoryLoaded: boolean

  // Selected LLM. Loaded from the org's server-side composer default on mount
  // (composerDefaultLLM) and overridable per-session by the user. When it differs
  // from composerDefaultLLM it is a session override sent explicitly on /composer/chat;
  // when it equals the default we omit `llm` and let the backend apply composer_llm.
  selectedLLM: ComposerLLMConfig | null
  // The org's server-side composer default (GET /organizations/settings → composer_llm).
  composerDefaultLLM: ComposerLLMConfig | null
  // The LLM the current run STARTED with — captured at send so resume rebuilds the
  // same model even if the user changes the default mid-run (resume requires `llm`).
  activeRunLLM: ComposerLLMConfig | null

  // A "Fix with Composer" handoff that arrived with no model resolvable. The
  // right panel stashes the diagnostic message here instead of starting a
  // modelless run; ComposerChat consumes it on mount to pre-fill the input and
  // prompt for a model. A fresh object each set so repeat handoffs re-fire.
  fixWithComposerRequest: { message: string } | null

  // Loading states
  isLoading: boolean
  isSaving: boolean
  isReverting: boolean
  error: string | null

  // SSE connection
  eventSource: EventSource | null

  // HITL: mid-turn agent question state (Phase 0). Independent of the legacy
  // `interrupt` SSE event handled at line ~852, which is a workflow-side gate.
  awaitingUserInput: boolean
  pendingRequestId: string | null
  submittingUserInput: boolean
  userInputError: { status: number; message: string } | null

  // Actions
  setWorkflowId: (id: string) => void
  setUserId: (id: string | null) => void
  setSelectedLLM: (llm: ComposerLLMConfig | null) => void
  // Set the org default (from settings). Also pre-selects it when nothing is selected yet.
  setComposerDefaultLLM: (llm: ComposerLLMConfig | null) => void
  // "Fix with Composer" handoff when no model is resolvable (see field above).
  requestFixWithComposer: (message: string) => void
  clearFixWithComposerRequest: () => void
  loadChatHistory: () => Promise<void>
  loadMoreChatHistory: () => Promise<void>
  loadChat: (chatId: string) => Promise<void>
  startNewChat: () => void
  // Always-focused model: re-point the currently-loaded chat's focus to the
  // open builder workflow (PATCH /composer/chat/{id}/focus) then refresh from
  // GET /chat/{id}. Used internally by sendMessage so an existing chat always
  // targets the previewed workflow (the BE ignores a send-time workflow_id for
  // existing chats — see py/app/api/composer.py). No-op when no chat is loaded.
  setChatFocus: (workflowId: string | null) => Promise<void>
  sendMessage: (
    message: string,
    onWorkflowChange?: (schema: WorkflowSchema) => void,
    options?: ComposerSendOptions
  ) => Promise<void>
  retryLastRun: () => Promise<void>
  saveChanges: (onWorkflowChange?: (schema: WorkflowSchema) => void) => Promise<void>
  revertChanges: (onWorkflowChange?: (schema: WorkflowSchema) => void) => Promise<void>
  cancelRun: () => Promise<void>
  reset: () => void
  cleanup: () => void

  // HITL actions
  handleUserInputRequest: (request: UserInputRequest) => void
  submitUserInputResponse: (response: UserInputResponse) => Promise<void>
  clearUserInputError: () => void

  // Internal actions
  _handleSSEEvent: (
    event: ComposerSSEEvent,
    onWorkflowChange?: (schema: WorkflowSchema) => void
  ) => void
  _attachReconnectingStream: (
    es: EventSource,
    opts: {
      chatId: string
      runId: string
      onWorkflowChange?: (schema: WorkflowSchema) => void
    }
  ) => void
  _updateBuildStep: (stepId: string, status: BuildStep['status']) => void
  _setError: (error: string | null) => void
}

const INITIAL_BUILD_STEPS: BuildStep[] = [
  { id: 'plan', name: 'Planning', status: 'pending', description: 'Analyzing requirements' },
  { id: 'skeleton', name: 'Structure', status: 'pending', description: 'Creating workflow skeleton' },
  { id: 'state', name: 'State Fields', status: 'pending', description: 'Adding state schema' },
  { id: 'nodes', name: 'Nodes', status: 'pending', description: 'Adding workflow nodes' },
  { id: 'edges', name: 'Connections', status: 'pending', description: 'Connecting nodes' },
]

function isSameLLM(
  a: ComposerLLMConfig | null,
  b: ComposerLLMConfig | null
): boolean {
  if (!a || !b) return a === b
  return (
    a.integration_name === b.integration_name &&
    a.provider_id === b.provider_id &&
    a.model_id === b.model_id
  )
}

// Internal helper — best-effort persistence of the user's active-chat
// choice. Silent failure if userId or org isn't set yet (e.g. mid-signin).
function persistActiveChat(
  userId: string | null,
  state: ComposerActiveChatStorage | null
) {
  if (!userId) return
  setComposerActiveChat(state, userId)
}

// The onWorkflowChange canvas-apply callback is supplied by the caller per send;
// capture the last one so retryLastRun can re-run the same turn with live canvas
// application intact (it isn't part of the serializable store state).
let lastOnWorkflowChange: ((schema: WorkflowSchema) => void) | undefined

export const useComposerStore = create<ComposerStore>((set, get) => ({
  // Initial state
  workflowId: null,
  userId: null,
  currentChatId: null,
  currentChatTitle: null,
  currentChatWorkflowId: null,
  currentChatTouchedWorkflowIds: [],
  chatHistoryNextCursor: null,
  isLoadingMoreHistory: false,
  messages: [],
  isRunning: false,
  runId: null,
  streamingContent: '',
  buildSteps: [],
  activeToolCalls: [],
  hasPendingChanges: false,
  pendingChanges: [],
  chatHistory: [],
  isLoadingHistory: false,
  chatHistoryLoaded: false,
  isLoading: false,
  isSaving: false,
  isReverting: false,
  selectedLLM: null,
  composerDefaultLLM: null,
  activeRunLLM: null,
  fixWithComposerRequest: null,
  error: null,
  eventSource: null,
  awaitingUserInput: false,
  pendingRequestId: null,
  submittingUserInput: false,
  userInputError: null,

  setSelectedLLM: (llm: ComposerLLMConfig | null) => {
    set({ selectedLLM: llm })
  },

  setComposerDefaultLLM: (llm: ComposerLLMConfig | null) => {
    // Pre-select the default only while the user hasn't chosen anything this session.
    const { selectedLLM } = get()
    set({
      composerDefaultLLM: llm,
      ...(selectedLLM === null ? { selectedLLM: llm } : {}),
    })
  },

  requestFixWithComposer: (message: string) => {
    set({ fixWithComposerRequest: { message } })
  },

  clearFixWithComposerRequest: () => {
    set({ fixWithComposerRequest: null })
  },

  setUserId: (id: string | null) => {
    // A different user has a different user-scoped chat list — force a reload.
    if (get().userId !== id) {
      set({ userId: id, chatHistoryLoaded: false })
    }
  },

  setWorkflowId: (id: string) => {
    // Composer chats are user-scoped (Track B), not workflow-bound. Switching
    // the open builder workflow must NOT wipe the chat, transcript, user-scoped
    // list, or SSE — the conversation persists and just retargets its focus to
    // the new workflow on the next send (always-focused model). Only the
    // builder context id changes. A freshly-created workflow opens a new chat
    // via startNewChat() in the mount effect, not here.
    if (get().workflowId !== id) {
      set({ workflowId: id })
    }
  },

  loadChatHistory: async () => {
    const { currentChatId, workflowId, userId, loadChat } = get()

    // User-scoped list: load it once. Workflow switches reuse it — re-fetching
    // on every switch flashed the dropdown "loading…" even though composer
    // chats aren't workflow-bound. (Reset on user change / reset().)
    if (get().chatHistoryLoaded) return

    set({ isLoadingHistory: true, error: null })

    // Collapse the builder-open waterfall (brief 2026-05-30-composer-builder-
    // open-latency): resolve the restore target from localStorage BEFORE any
    // network call so the transcript fetch (loadChat) and the dropdown list
    // (listChats) fire CONCURRENTLY instead of chaining. The list only feeds
    // the chat picker — the transcript must not wait on it.
    const shouldRestore = !currentChatId && !!workflowId
    const stored = shouldRestore && userId ? getComposerActiveChat(userId) : null

    // Case A (warm, common): a concrete stored chat — load its transcript
    // immediately, in parallel with listChats below. loadChat owns its own
    // messages/isLoading state, so fire-and-forget (404 clears the stale id).
    if (stored?.chatId) {
      loadChat(stored.chatId).catch(() => {
        if (userId) clearComposerActiveChat(userId)
      })
    }

    try {
      // Track B: user-scoped, not workflow-scoped. First page is 10 items —
      // the dropdown shows 10 + "Show more" (cursor pagination).
      const page = await composerAPI.listChats({ limit: 10 })
      const chats: ComposerChatSummary[] = page.items.map((item) => ({
        id: item.id,
        title: item.title,
        created_at: item.created_at,
        updated_at: item.updated_at,
        is_running: item.is_running,
      }))

      set({
        chatHistory: chats,
        chatHistoryNextCursor: page.next_cursor,
        isLoadingHistory: false,
        chatHistoryLoaded: true,
      })

      // Case C: no stored intent at all → auto-load the most recent chat (this
      // is the one path that genuinely needs the list). A concrete stored chat
      // was already fired above (Case A); a stored "new chat" intent
      // (stored && !stored.chatId, Case B) intentionally loads nothing.
      if (shouldRestore && !stored && chats.length > 0) {
        loadChat(chats[0].id).catch(() => {
          if (get().workflowId === workflowId) {
            console.error('[Composer Store] Failed to auto-load recent chat')
          }
        })
      }
    } catch (err) {
      set({
        error: err instanceof Error ? err.message : 'Failed to load chat history',
        isLoadingHistory: false,
      })
    }
  },

  loadMoreChatHistory: async () => {
    const { chatHistoryNextCursor, isLoadingMoreHistory } = get()
    if (!chatHistoryNextCursor || isLoadingMoreHistory) return

    set({ isLoadingMoreHistory: true })

    try {
      const page = await composerAPI.listChats({
        limit: 10,
        cursor: chatHistoryNextCursor,
      })
      const more: ComposerChatSummary[] = page.items.map((item) => ({
        id: item.id,
        title: item.title,
        created_at: item.created_at,
        updated_at: item.updated_at,
        is_running: item.is_running,
      }))
      set((state) => ({
        chatHistory: [...state.chatHistory, ...more],
        chatHistoryNextCursor: page.next_cursor,
        isLoadingMoreHistory: false,
      }))
    } catch (err) {
      set({
        error: err instanceof Error ? err.message : 'Failed to load more chats',
        isLoadingMoreHistory: false,
      })
    }
  },

  loadChat: async (chatId: string) => {
    const { userId } = get()
    set({ isLoading: true, error: null })

    try {
      const chat = await composerAPI.getChat(chatId)

      // Use has_pending_changes from API as the source of truth
      // Backend updates this value after save/revert operations
      set({
        currentChatId: chat.id,
        currentChatTitle: chat.title,
        // Track B: capture focused workflow + every touched workflow so the
        // focus badge and (future) multi-workflow UI have the data.
        currentChatWorkflowId: chat.workflow_id,
        currentChatTouchedWorkflowIds: chat.touched_workflow_ids ?? [],
        messages: chat.messages,
        hasPendingChanges: chat.has_pending_changes,
        isLoading: false,
      })

      // Persist so that reload / workflow-switch returns to this chat.
      persistActiveChat(userId, { chatId: chat.id })

      // Rehydrate HITL widget if the backend reports a pending question for
      // this chat (Redis sentinel + audit row joined server-side). Same path
      // as the SSE event — see backend response §4.1 / §1.1.
      if (chat.pending_user_input_request) {
        get().handleUserInputRequest(chat.pending_user_input_request)
      }

      // If the chat is running, reconnect to its stream — but do NOT await it.
      // Messages + isLoading:false are already set above, so first paint must
      // not block on getStatus/SSE (brief §5). Runs in the background.
      if (chat.running_id) {
        void (async () => {
          const status = await composerAPI.getStatus(chatId)
          if (status.is_running && status.run_status) {
            set({ isRunning: true, runId: status.run_status.run_id })
            const eventSource = composerAPI.createSSEConnection(chatId, status.run_status.run_id)
            if (eventSource) {
              set({ eventSource })
              eventSource.onmessage = (event) => {
                try {
                  const data = JSON.parse(event.data) as ComposerSSEEvent
                  get()._handleSSEEvent(data)
                } catch (e) {
                  console.error('[Composer Store] Failed to parse SSE event:', e)
                }
              }
              eventSource.onerror = () => {
                eventSource.close()
                set({ eventSource: null, isRunning: false, runId: null })
              }
            }
          }
        })().catch((e) => console.error('[Composer Store] reconnect failed:', e))
      }
    } catch (err) {
      set({
        error: err instanceof Error ? err.message : 'Failed to load chat',
        isLoading: false,
      })
    }
  },

  startNewChat: () => {
    const { cleanup, userId } = get()
    cleanup()
    set({
      currentChatId: null,
      currentChatTitle: null,
      currentChatWorkflowId: null,
      currentChatTouchedWorkflowIds: [],
      messages: [],
      hasPendingChanges: false,
      pendingChanges: [],
      // No active run yet in a fresh chat — the next send recaptures it.
      activeRunLLM: null,
      error: null,
    })
    // Persist the user's "new chat (builder default focus)" intent so that
    // reload / workflow-switch keeps the new-chat shell instead of auto-
    // loading the most recent.
    persistActiveChat(userId, { chatId: null, pendingFocus: 'default' })
  },

  setChatFocus: async (workflowId: string | null) => {
    const { currentChatId } = get()
    // Internal caller (sendMessage) only invokes this with a chat loaded.
    if (!currentChatId) return

    set({ error: null })

    try {
      await composerAPI.setFocus(currentChatId, workflowId)
      // Reload chat to refresh workflow_id + touched_workflow_ids from the
      // authoritative source. PATCH only echoes workflow_id; touched is
      // computed server-side and may include the just-focused workflow if
      // the seed-on-focus path fired.
      const chat = await composerAPI.getChat(currentChatId)
      set({
        currentChatWorkflowId: chat.workflow_id,
        currentChatTouchedWorkflowIds: chat.touched_workflow_ids ?? [],
        hasPendingChanges: chat.has_pending_changes,
      })
    } catch (err) {
      set({ error: err instanceof Error ? err.message : 'Failed to change focus' })
    }
  },

  sendMessage: async (
    message: string,
    onWorkflowChange?: (schema: WorkflowSchema) => void,
    options?: ComposerSendOptions
  ) => {
    lastOnWorkflowChange = onWorkflowChange
    const {
      workflowId,
      currentChatId,
      currentChatWorkflowId,
      selectedLLM,
      composerDefaultLLM,
      userId,
      cleanup,
    } = get()

    // Honor an active rate-limit window — refuse to start a new run until it elapses.
    const rateLimited = useRateLimitStore.getState().remainingSeconds()
    if (rateLimited > 0) {
      notifyRateLimited(rateLimited)
      return
    }

    // The effective model for this run. When it equals the org default we omit `llm`
    // and let the backend apply composer_llm; a session override is sent explicitly.
    // Either way capture it as the run's LLM so resume rebuilds the same model.
    const effectiveLLM = selectedLLM ?? composerDefaultLLM
    const llmOverride =
      selectedLLM && !isSameLLM(selectedLLM, composerDefaultLLM) ? selectedLLM : null
    set({ activeRunLLM: effectiveLLM })

    // Always-focused model: the composer targets the workflow currently being
    // previewed in the builder — null when none is open / it's unsaved ('new').
    const targetWorkflowId = workflowId && workflowId !== 'new' ? workflowId : null

    // Cleanup any existing connection
    cleanup()

    // Add user message to UI. The bubble shows the typed text + chips; the
    // request carries the folded apiMessage (attachment contents inlined).
    const userMessage: ComposerMessage = {
      id: `user-${Date.now()}`,
      role: 'human',
      content: [{ type: 'text', text: message }],
      ...(options?.attachments?.length ? { attachments: options.attachments } : {}),
      created_at: new Date().toISOString(),
    }

    // Add placeholder for assistant message
    const assistantMessage: ComposerMessage = {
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
      buildSteps: INITIAL_BUILD_STEPS.map((step) => ({ ...step, status: 'pending' as const })),
      activeToolCalls: [],
      error: null,
    }))

    try {
      // Existing chat: the BE ignores a send-time workflow_id and uses the
      // chat's stored focus, so re-point it to the open workflow first when it
      // differs (PATCH /focus). New chat: create it focused on the open
      // workflow (or unfocused → null when none is previewed).
      if (currentChatId && currentChatWorkflowId !== targetWorkflowId) {
        await get().setChatFocus(targetWorkflowId)
      }
      const response = await composerAPI.sendMessage({
        workflow_id: currentChatId ? undefined : (targetWorkflowId ?? undefined),
        composer_chat_id: currentChatId || undefined,
        message: options?.apiMessage ?? message,
        ...(llmOverride ? { llm: llmOverride } : {}),
      })

      // Persist the now-real chat id so reload returns to this conversation.
      persistActiveChat(userId, { chatId: response.composer_chat_id })

      set({
        currentChatId: response.composer_chat_id,
        // Mirror the focus the BE confirmed (the open workflow, or null when
        // none is being previewed).
        currentChatWorkflowId: response.workflow_id,
        runId: response.run_id,
      })

      // Connect to SSE stream
      const eventSource = composerAPI.createSSEConnection(
        response.composer_chat_id,
        response.run_id
      )

      if (!eventSource) {
        throw new Error('Failed to create SSE connection')
      }

      set({ eventSource })

      // Reconnect-capable SSE wiring. The backend keeps long runs alive with
      // heartbeats, so a transport drop is usually a transient network blip,
      // not a real failure — retry the same run with backoff before declaring
      // "Run failed". Replayed tool_call/tool_result events are de-duplicated
      // in _handleSSEEvent.
      const sseChatId = response.composer_chat_id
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
            const data = JSON.parse(event.data) as ComposerSSEEvent
            get()._handleSSEEvent(data, onWorkflowChange)
          } catch (e) {
            console.error('[Composer Store] Failed to parse SSE event:', e)
          }
        }

        es.onerror = (error) => {
          // Expected close: a terminal handler (done/error/cancelled/interrupted)
          // already cleared eventSource/isRunning — ignore. Also covers the
          // paused-on-HITL state (isRunning=false) where a drop is benign.
          const currentState = get()
          if (!currentState.eventSource || !currentState.isRunning) {
            return
          }

          es.close()

          if (sseReconnects < MAX_SSE_RECONNECTS) {
            sseReconnects++
            const delay = 1000 * 2 ** (sseReconnects - 1) // 1s, 2s, 4s
            setTimeout(() => {
              // Bail if the run ended or the user moved to another run meanwhile.
              if (!get().isRunning || get().runId !== sseRunId) return
              const reEs = composerAPI.createSSEConnection(sseChatId, sseRunId)
              if (!reEs) {
                failWithError(get().streamingContent || 'Connection lost')
                return
              }
              set({ eventSource: reEs })
              attachHandlers(reEs)
            }, delay)
            return
          }

          console.error('[Composer Store] SSE error (retries exhausted) — reconciling:', error)
          // No terminal `done`/`error` arrived (a spurious proxy/Redis cut). The
          // run most likely finished on the backend, so refetch the canonical
          // transcript before painting "Run failed": adopt it if the run is no
          // longer running; only fail if it's still live or the refetch throws.
          void (async () => {
            if (!get().isRunning || get().runId !== sseRunId) return
            try {
              const chat = await composerAPI.getChat(sseChatId)
              if (get().runId !== sseRunId) return
              const last = chat.messages[chat.messages.length - 1]
              const stillRunning = last?.role === 'ai' && last.running_status === 'running'
              if (!stillRunning) {
                set({
                  messages: chat.messages,
                  hasPendingChanges: chat.has_pending_changes,
                  isRunning: false,
                  runId: null,
                  eventSource: null,
                  streamingContent: '',
                  buildSteps: [],
                  activeToolCalls: [],
                })
                return
              }
            } catch (e) {
              console.error('[Composer Store] reconcile after bare close failed:', e)
            }
            failWithError(get().streamingContent || 'Connection lost')
          })()
        }
      }

      attachHandlers(eventSource)
    } catch (err) {
      // 409: the chat is mid-question (a pending HITL interrupt). Don't paint a
      // failed turn — drop the optimistic messages, surface the open question,
      // and tell the user to answer it before retrying. The POST only succeeds
      // once the interrupt is resolved (POST /composer/chat/{id}/resume).
      if (err instanceof ComposerSendError && err.status === 409) {
        toast.error('This chat has a pending question — answer it first, then try again.')
        if (currentChatId) {
          // Canonical rehydrate: replaces messages with the server transcript
          // (removing the optimistic turn) and re-renders the pending widget.
          await get().loadChat(currentChatId)
        } else {
          set((state) => ({ messages: state.messages.slice(0, -2) }))
        }
        set({ isRunning: false, error: null })
        return
      }

      // Run-admission denial (403/429): the gate ran before any run row, so
      // no runId/eventSource was assigned yet. Mirror the 409 cleanup — drop the
      // optimistic user+assistant turn, reset run state, and show the CTA (not a
      // red error bubble).
      if (isWorkspaceLimitError(err)) {
        set((state) => ({ messages: state.messages.slice(0, -2) }))
        set({ isRunning: false, runId: null, error: null })
        handleWorkspaceLimit(err)
        return
      }

      set((state) => {
        // Update the last assistant message to show error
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

  saveChanges: async (onWorkflowChange?: (schema: WorkflowSchema) => void) => {
    const { currentChatId } = get()
    if (!currentChatId) return

    set({ isSaving: true, error: null })

    try {
      const response = await composerAPI.saveChanges(currentChatId)
      set({
        hasPendingChanges: false,
        pendingChanges: [],
        isSaving: false,
      })

      // Emit WS sync event if workflow_sync is present in response
      if (response.workflow_sync) {
        const syncData = response.workflow_sync

        // Apply the HTTP response's input directly to loadedWorkflow.
        // The backend now returns syncData.input as the canonical post-save
        // values bag ({value, type}); this mirrors the JOINED merge in
        // hooks/use-workflow-socket.ts so the canvas useEffect re-renders
        // the Start Node from the same source of truth. The fall-through
        // to the prior loadedWorkflow.inputParameters protects against
        // older backends that omit input.
        const syncStore = useWorkflowSyncStore.getState()
        const currentLoaded = syncStore.loadedWorkflow
        const workflowWithInput = {
          ...syncData.workflow,
          state_schema: syncData.workflow.state_schema ?? {},
          inputParameters: syncData.input ?? currentLoaded?.inputParameters ?? {},
        }
        syncStore.setLoadedWorkflow(
          workflowWithInput as unknown as JoinedEvent['workflow'],
          syncData.edit_version,
          syncStore.loadedWorkflowLiveDeploymentId,
        )

        const socket = socketClient.getSocket()
        if (socket?.connected) {
          // Read input from the live store — already updated above with
          // syncData.input ?? prior — so the broadcast carries the same
          // value we just persisted locally.
          const liveInput = useWorkflowSyncStore.getState().loadedWorkflow
            ?.inputParameters as WorkflowExternalSyncEvent['input']

          const syncPayload = {
            type: 'workflow:external-sync' as const,
            workflowId: syncData.workflow_id,
            source: 'composer' as const,
            editVersion: syncData.edit_version,
            changesMade: [],
            workflow: {
              nodes: syncData.workflow.nodes,
              edges: syncData.workflow.edges,
              metadata: syncData.workflow.metadata,
              state_schema: syncData.workflow.state_schema ?? {},
            },
            ...(liveInput !== undefined ? { input: liveInput } : {}),
          }
          socket.emit(EMIT_EVENTS.WORKFLOW_EXTERNAL_SYNC, syncPayload)
        }

        // Trigger canvas refresh callback if provided
        if (onWorkflowChange) {
          onWorkflowChange({
            nodes: syncData.workflow.nodes,
            edges: syncData.workflow.edges,
            metadata: syncData.workflow.metadata,
            state_schema: syncData.workflow.state_schema ?? {},
          } as unknown as WorkflowSchema)
        }
      }
    } catch (err) {
      set({
        error: err instanceof Error ? err.message : 'Failed to save changes',
        isSaving: false,
      })
    }
  },

  revertChanges: async (onWorkflowChange?: (schema: WorkflowSchema) => void) => {
    const { currentChatId } = get()
    if (!currentChatId) return

    set({ isReverting: true, error: null })

    try {
      const response = await composerAPI.revertChanges(currentChatId)
      set({
        hasPendingChanges: false,
        pendingChanges: [],
        isReverting: false,
      })

      // Emit WS sync event if workflow_sync is present in response
      if (response.workflow_sync) {
        const syncData = response.workflow_sync

        // Apply the HTTP response's input directly to loadedWorkflow so the
        // canvas useEffect re-renders the Start Node from the reverted-to
        // state. Mirrors the JOINED merge; falls back to prior input for
        // older backends that omit the field.
        const syncStore = useWorkflowSyncStore.getState()
        const currentLoaded = syncStore.loadedWorkflow
        const workflowWithInput = {
          ...syncData.workflow,
          state_schema: syncData.workflow.state_schema ?? {},
          inputParameters: syncData.input ?? currentLoaded?.inputParameters ?? {},
        }
        syncStore.setLoadedWorkflow(
          workflowWithInput as unknown as JoinedEvent['workflow'],
          syncData.edit_version,
          syncStore.loadedWorkflowLiveDeploymentId,
        )

        const socket = socketClient.getSocket()
        if (socket?.connected) {
          // Read input from the live store — already updated above — so the
          // broadcast carries the same value we just persisted locally.
          const liveInput = useWorkflowSyncStore.getState().loadedWorkflow
            ?.inputParameters as WorkflowExternalSyncEvent['input']

          const syncPayload = {
            type: 'workflow:external-sync' as const,
            workflowId: syncData.workflow_id,
            source: 'composer' as const,
            editVersion: syncData.edit_version,
            changesMade: [],
            workflow: {
              nodes: syncData.workflow.nodes,
              edges: syncData.workflow.edges,
              metadata: syncData.workflow.metadata,
              state_schema: syncData.workflow.state_schema ?? {},
            },
            ...(liveInput !== undefined ? { input: liveInput } : {}),
          }
          socket.emit(EMIT_EVENTS.WORKFLOW_EXTERNAL_SYNC, syncPayload)
        }

        // Trigger canvas refresh callback if provided
        if (onWorkflowChange) {
          onWorkflowChange({
            nodes: syncData.workflow.nodes,
            edges: syncData.workflow.edges,
            metadata: syncData.workflow.metadata,
            state_schema: syncData.workflow.state_schema ?? {},
          } as unknown as WorkflowSchema)
        }
      }
    } catch (err) {
      set({
        error: err instanceof Error ? err.message : 'Failed to revert changes',
        isReverting: false,
      })
    }
  },

  // Re-attempt the last turn after a (typically transient) failure. Drops the
  // failed turn — the trailing user message and its errored AI reply — then
  // re-sends the same prompt, reusing the last canvas-apply callback so workflow
  // changes still render live on the retry.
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
      lastOnWorkflowChange,
      attachments.length ? { apiMessage, attachments } : undefined
    )
  },

  cancelRun: async () => {
    const { currentChatId, eventSource } = get()

    // Close SSE connection
    if (eventSource) {
      eventSource.close()
    }

    if (currentChatId) {
      try {
        await composerAPI.cancel(currentChatId)
      } catch (err) {
        console.error('[Composer Store] Failed to cancel run:', err)
      }
    }

    set((state) => {
      // Update the last assistant message to show cancelled
      const updatedMessages = [...state.messages]
      const lastIndex = updatedMessages.length - 1
      const lastMessage = updatedMessages[lastIndex]
      if (lastMessage?.role === 'ai' && lastMessage.running_status === 'running') {
        updatedMessages[lastIndex] = {
          ...lastMessage,
          running_status: 'cancelled',
          content: [
            { type: 'text', text: state.streamingContent + '\n\n*Cancelled by user*' },
          ],
        }
      }
      return {
        eventSource: null,
        isRunning: false,
        runId: null,
        buildSteps: [],
        activeToolCalls: [],
        messages: updatedMessages,
      }
    })
  },

  reset: () => {
    const { cleanup, userId } = get()
    cleanup()
    // Org-change reset path: clear the persisted active-chat for the
    // user under the *previous* org. The new org will populate its own
    // entry on next pick. We do NOT clear other orgs' entries — they
    // stay scoped per org and remain valid if the user switches back.
    if (userId) {
      clearComposerActiveChat(userId)
    }
    set({
      workflowId: null,
      currentChatId: null,
      currentChatTitle: null,
      currentChatWorkflowId: null,
      currentChatTouchedWorkflowIds: [],
      chatHistoryNextCursor: null,
      isLoadingMoreHistory: false,
      messages: [],
      isRunning: false,
      runId: null,
      streamingContent: '',
      buildSteps: [],
      activeToolCalls: [],
      hasPendingChanges: false,
      pendingChanges: [],
      chatHistory: [],
      isLoadingHistory: false,
      chatHistoryLoaded: false,
      isLoading: false,
      isSaving: false,
      isReverting: false,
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

      // Idempotency: if the last AI message already has a block for this
      // request_id (e.g. duplicate SSE delivery, or rehydration after loadChat
      // already saw this question), keep the state flags fresh but don't
      // re-append the block.
      const alreadyHasBlock =
        lastMessage?.role === 'ai' &&
        lastMessage.content.some(
          (b) =>
            b.type === 'user_input_request' &&
            b.request.request_id === request.request_id
        )
      if (alreadyHasBlock) {
        return {
          // Paused waiting for the user — stop the streaming spinner. The SSE
          // stays open (backend keeps it alive with heartbeats).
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
        // Synthesize one so the question is never dropped.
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
        // Paused waiting for the user — stop the streaming spinner. The SSE
        // stays open (backend keeps it alive with heartbeats) so the
        // post-answer stream still flows.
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
    // Resume must rebuild the SAME model the chat started with — prefer the captured
    // run LLM; fall back to the live selection (e.g. after a reload where the run
    // wasn't started this session).
    const resumeLLM = activeRunLLM ?? selectedLLM
    if (!resumeLLM) {
      set({ userInputError: { status: 0, message: 'No LLM selected for this run' } })
      return
    }

    set({ submittingUserInput: true, userInputError: null })

    try {
      const resumeResp = await composerAPI.resumeComposer(currentChatId, {
        request_id: pendingRequestId,
        response,
        llm: resumeLLM,
      })

      // Backend issues a fresh run_id for the resumed execution (LangGraph 1.x
      // semantics: resume = fresh stream). The original SSE channel is dead;
      // close it and open a new EventSource against the new run_id so the
      // post-resume agent events reach us.
      if (oldEventSource) {
        oldEventSource.close()
      }

      const newEventSource = composerAPI.createSSEConnection(
        currentChatId,
        resumeResp.run_id
      )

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

      // Flip the request block to answered, append the response echo, swap in
      // the new run_id + EventSource, mark the chat as running again.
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
      const isResumeErr = err instanceof ComposerResumeError
      const status = isResumeErr ? err.status : 0
      const message = isResumeErr
        ? err.detail || err.message
        : err instanceof Error
          ? err.message
          : 'Resume failed'

      // 410 means the question is no longer active on the backend — unlock the
      // composer input so the user can move on (brief §4.2). The widget keeps
      // pendingRequestId so it can still render its stale-state banner.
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
  _attachReconnectingStream: (es, { chatId, runId, onWorkflowChange }) => {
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
          const data = JSON.parse(event.data) as ComposerSSEEvent
          get()._handleSSEEvent(data, onWorkflowChange)
        } catch (e) {
          console.error('[Composer Store] Failed to parse resume SSE event:', e)
        }
      }

      conn.onerror = (error) => {
        // Expected close: a terminal handler (done/error/cancelled/interrupted)
        // already cleared eventSource/isRunning — ignore. Also covers the
        // paused-on-HITL state where a drop is benign.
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
            const reEs = composerAPI.createSSEConnection(chatId, runId)
            if (!reEs) {
              failWithError(get().streamingContent || 'Connection lost')
              return
            }
            set({ eventSource: reEs })
            attach(reEs)
          }, delay)
          return
        }

        console.error('[Composer Store] Resume SSE error (retries exhausted):', error)
        failWithError(get().streamingContent || 'Connection lost')
      }
    }

    attach(es)
  },

  _handleSSEEvent: (event: ComposerSSEEvent, onWorkflowChange?: (schema: WorkflowSchema) => void) => {
    const { _updateBuildStep } = get()

    switch (event.type) {
      case 'heartbeat':
        // Backend keep-alive during inter-event gaps (model thinking / large
        // tool-result processing). Pure no-op — must NOT touch state.
        break

      case 'metadata':
        _updateBuildStep('plan', 'running')
        break

      case 'tool_call': {
        // Generate a unique tool_call_id
        const toolCallId = event.data.tool_call_id || `${event.data.tool}-${Date.now()}`

        // Add tool call to activeToolCalls for streaming display
        const newToolCall: ComposerToolCall = {
          id: toolCallId,
          tool: event.data.tool,
          input: event.data.input,
          status: 'running',
          timestamp: event.data.timestamp,
        }

        // Also add to the current message's content for inline display
        set((state) => {
          const lastIndex = state.messages.length - 1
          const lastMessage = state.messages[lastIndex]

          // Dedup: a history replay (e.g. reconnect to a still-running resumed
          // run) can re-deliver this tool_call. Skip if its id is already present.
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

          return {
            activeToolCalls: [...state.activeToolCalls, newToolCall],
          }
        })
        break
      }

      case 'tool_result': {
        // Handle tool results - update tool call status and add output
        const toolResultName = event.data.tool.toLowerCase()
        const toolCallId = event.data.tool_call_id || ''

        // Update build steps based on tool
        if (toolResultName.includes('plan')) {
          _updateBuildStep('plan', 'completed')
          _updateBuildStep('skeleton', 'running')
        } else if (toolResultName.includes('skeleton')) {
          _updateBuildStep('skeleton', 'completed')
          _updateBuildStep('state', 'running')
        } else if (toolResultName.includes('state')) {
          _updateBuildStep('state', 'completed')
          _updateBuildStep('nodes', 'running')
        } else if (toolResultName.includes('node')) {
          _updateBuildStep('nodes', 'completed')
          _updateBuildStep('edges', 'running')
        } else if (toolResultName.includes('edge')) {
          _updateBuildStep('edges', 'completed')
        }

        // Update tool call with result and add to message content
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

          // Find the most recent matching tool call that's still running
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

          // Add tool result to the current message's content (immutable update)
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
            return {
              messages: updatedMessages,
              activeToolCalls: toolCalls,
            }
          }

          return {
            activeToolCalls: toolCalls,
          }
        })
        const diagnostics = diagnosticsFromPayload(event.data.output)
        if (diagnostics.length > 0 && typeof window !== 'undefined') {
          window.dispatchEvent(new CustomEvent('workflow:diagnostics', {
            detail: { workflowId: get().workflowId, diagnostics },
          }))
        }
        break
      }

      case 'workflow_change':
        set((state) => ({
          hasPendingChanges: event.data.has_pending_changes,
          pendingChanges: event.data.changes_made,
        }))

        // Emit workflow:external-sync to WebSocket for other users
        if (event.data.workflow && event.data.changes_made.length > 0) {
          const socket = socketClient.getSocket()
          if (socket?.connected) {
            // Cast to unknown first to safely convert between similar types
            const syncPayload = {
              type: 'workflow:external-sync' as const,
              workflowId: event.data.workflow_id,
              source: 'composer' as const,
              editVersion: event.data.edit_version,
              changesMade: event.data.changes_made,
              workflow: {
                nodes: event.data.workflow.nodes,
                edges: event.data.workflow.edges,
                metadata: event.data.workflow.metadata,
                state_schema: event.data.workflow.state_schema ?? {},
              },
              ...(event.data.input !== undefined ? { input: event.data.input } : {}),
            }
            socket.emit(EMIT_EVENTS.WORKFLOW_EXTERNAL_SYNC, syncPayload)
          }

          // Trigger canvas refresh callback if provided
          if (onWorkflowChange) {
            // Transform workflow data to WorkflowSchema format for canvas update
            onWorkflowChange({
              nodes: event.data.workflow.nodes,
              edges: event.data.workflow.edges,
              metadata: event.data.workflow.metadata,
              state_schema: event.data.workflow.state_schema ?? {},
            } as unknown as WorkflowSchema)
          }
        }
        break

      case 'workflow_sync':
        // New event from apply_workflow_changes tool
        // Emit workflow:external-sync to WebSocket for other users
        if (event.data.workflow && event.data.changes_made.length > 0) {
          const socket = socketClient.getSocket()
          if (socket?.connected) {
            const syncPayload = {
              type: 'workflow:external-sync' as const,
              workflowId: event.data.workflow_id,
              source: 'composer' as const,
              editVersion: event.data.edit_version,
              changesMade: event.data.changes_made.map((change) => ({
                action: 'update' as const,
                details: change,
              })),
              workflow: {
                nodes: event.data.workflow.nodes,
                edges: event.data.workflow.edges,
                metadata: event.data.workflow.metadata,
                state_schema: event.data.workflow.state_schema ?? {},
              },
              ...(event.data.input !== undefined ? { input: event.data.input } : {}),
            }
            socket.emit(EMIT_EVENTS.WORKFLOW_EXTERNAL_SYNC, syncPayload)
          }

          // Trigger canvas refresh callback if provided
          if (onWorkflowChange) {
            onWorkflowChange({
              nodes: event.data.workflow.nodes,
              edges: event.data.workflow.edges,
              metadata: event.data.workflow.metadata,
              state_schema: event.data.workflow.state_schema ?? {},
            } as unknown as WorkflowSchema)
          }
        }
        break

      case 'response_chunk': {
        // Handle both string and array formats
        const chunk = event.data.chunk
        let textToAdd = ''

        if (typeof chunk === 'string') {
          textToAdd = chunk
        } else if (Array.isArray(chunk)) {
          // Extract text from array of chunk parts
          textToAdd = chunk
            .filter((part) => part.type === 'text' && part.text)
            .map((part) => part.text)
            .join('')
        }

        if (textToAdd) {
          // Add text directly to message.content to maintain correct order with tool calls
          set((state) => {
            const lastIndex = state.messages.length - 1
            const lastMessage = state.messages[lastIndex]

            if (lastMessage?.role === 'ai') {
              const content = [...lastMessage.content]
              const lastBlock = content[content.length - 1]

              // If last block is text, append to it; otherwise create new text block
              if (lastBlock?.type === 'text') {
                content[content.length - 1] = {
                  ...lastBlock,
                  text: lastBlock.text + textToAdd,
                }
              } else {
                content.push({ type: 'text', text: textToAdd })
              }

              // Create new message object for proper React re-render
              const updatedMessages = [
                ...state.messages.slice(0, lastIndex),
                { ...lastMessage, content },
              ]

              return {
                messages: updatedMessages,
                streamingContent: state.streamingContent + textToAdd,
              }
            }

            return state
          })
        }
        break
      }

      case 'subagent_start':
        // Could show subagent indicator
        break

      case 'user_input_request':
        // HITL: agent paused mid-turn to ask a question. Defer to the dedicated
        // action so the same path is reused if we ever rehydrate from chat detail.
        get().handleUserInputRequest(event.data)
        break

      case 'interrupt':
        // Handle interrupt - show confirmation dialog
        set({ error: `Action requires confirmation: ${event.data.message}` })
        break

      case 'done': {
        // Close SSE connection first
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
              buildSteps: [],
              activeToolCalls: [],
              streamingContent: '',
              hasPendingChanges: false,
              messages: updatedMessages,
              error: errorText,
            }
          })
          break
        }

        // Mark the last AI message as completed so it stays visible
        // even if the getChat() reload below fails or is delayed.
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
            buildSteps: [],
            activeToolCalls: [],
            streamingContent: '',
            hasPendingChanges: event.data.has_workflow_changes,
            messages: updatedMessages,
          }
        })

        // Reload chat to get properly ordered content from API
        // The backend stores content blocks (text, tool_call, tool_result) in correct order
        if (currentChatId) {
          composerAPI.getChat(currentChatId).then((chat) => {
            set({
              messages: chat.messages,
              hasPendingChanges: chat.has_pending_changes,
            })
          }).catch((err) => {
            console.error('[Composer Store] Failed to reload chat after done:', err)
          })
        }

        break
      }

      case 'error': {
        // on the exact event shape — detected defensively).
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
          return {
            messages: updatedMessages,
            isRunning: false,
            runId: null,
            error: errorText,
          }
        })

        const { eventSource: es } = get()
        if (es) {
          es.close()
          set({ eventSource: null })
        }
        break
      }

      case 'cancelled':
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
          return {
            messages: updatedMessages,
            isRunning: false,
            runId: null,
          }
        })

        const { eventSource: esc } = get()
        if (esc) {
          esc.close()
          set({ eventSource: null })
        }
        break

      case 'interrupted': {
        // History-only terminal (seen only on a reconnect replay, never live).
        // Clean close: stop the spinner, keep any rehydrated HITL widget intact,
        // never paint "Run failed".
        const { eventSource: esIntr } = get()
        if (esIntr) {
          esIntr.close()
        }
        set({ eventSource: null, isRunning: false, runId: null })
        break
      }

      case 'run_resumed': {
        // Backend auto-resume signal — fires when the OAuth callback (Phase 1b)
        // triggers a composer resume server-side. The old run's SSE is about to
        // be torn down; swap to the new run_id's channel so we keep receiving
        // post-resume agent output. Symmetric to the manual-resume SSE swap in
        // submitUserInputResponse (~line 706), just driven by an SSE event
        // instead of an HTTP response body.
        const newRunId = event.new_run_id
        const {
          currentChatId,
          pendingRequestId: priorRequestId,
          eventSource: oldES,
        } = get()

        if (!currentChatId) {
          console.error('[Composer Store] run_resumed without currentChatId')
          break
        }

        if (oldES) {
          oldES.close()
        }

        const newES = composerAPI.createSSEConnection(currentChatId, newRunId)
        if (!newES) {
          console.error(
            '[Composer Store] run_resumed: failed to open SSE on new run_id'
          )
          set({ eventSource: null, isRunning: false, runId: null })
          break
        }

        // Same reconnect-capable wiring as the manual resume above — a transient
        // drop on the post-auto-resume channel retries instead of ending the turn.
        get()._attachReconnectingStream(newES, {
          chatId: currentChatId,
          runId: newRunId,
          onWorkflowChange,
        })

        set((state) => {
          const updatedMessages = [...state.messages]
          const lastIdx = updatedMessages.length - 1
          const lastMessage = updatedMessages[lastIdx]

          if (lastMessage?.role === 'ai' && priorRequestId) {
            const updatedContent: ContentBlock[] = lastMessage.content.map(
              (block) =>
                block.type === 'user_input_request' &&
                block.request.request_id === priorRequestId
                  ? { ...block, answered: true }
                  : block
            )
            updatedMessages[lastIdx] = {
              ...lastMessage,
              content: updatedContent,
            }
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

  _updateBuildStep: (stepId: string, status: BuildStep['status']) => {
    set((state) => ({
      buildSteps: state.buildSteps.map((step) =>
        step.id === stepId ? { ...step, status } : step
      ),
    }))
  },

  _setError: (error: string | null) => {
    set({ error })
  },
}))

// Listen for organization changes
if (typeof window !== 'undefined') {
  window.addEventListener('organization-changed', () => {
    useComposerStore.getState().reset()
  })
}
