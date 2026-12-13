/**
 * Assistant Types
 * Types for the agentic Assistant chat (the standard-chat surface, served by
 * the backend's `/assistant/*` API). The message content-block vocabulary, the
 * HITL request/response unions, and the LLM config are IDENTICAL to composer —
 * so they are re-used from `@/lib/types/composer` rather than duplicated. Only
 * the request/response envelopes differ: the assistant calls the same UUID
 * `chat_id` (composer calls it `composer_chat_id`) and has no workflow concept
 * (no workflow_id / focus / save / revert).
 *
 * See brief: brief-from-modulex/2026-06-10-assistant-chat.md (§2–§5).
 */

import type {
  ComposerLLMConfig,
  ComposerMessage,
  UserInputRequest,
  UserInputResponse,
  ComposerToolCallEvent,
  ComposerToolResultEvent,
  ComposerResponseChunkEvent,
  ComposerUserInputRequestEvent,
  ComposerErrorEvent,
  ComposerCancelledEvent,
  ComposerRunResumedEvent,
  ComposerHeartbeatEvent,
  ComposerInterruptedEvent,
} from '@/lib/types/composer'

// Re-export the shared vocabulary under assistant-friendly aliases so assistant
// code can import everything it needs from one module. These are the SAME types
// the composer renderer consumes — keeping them shared keeps the two surfaces in
// lockstep (the brief guarantees the block vocabulary is identical).
export type {
  ComposerLLMConfig as AssistantLLMConfig,
  ComposerMessage as AssistantMessage,
  ContentBlock,
  TextContentBlock,
  ToolCallContentBlock,
  ToolResultContentBlock,
  UserInputRequestContentBlock,
  UserInputResponseContentBlock,
  UserInputRequest,
  UserInputResponse,
  SingleChoiceRequest,
  MultiChoiceRequest,
  YesNoRequest,
  FreeTextRequest,
  CredentialRequest,
  CredentialAuthOption,
  CredentialAuthType,
  ChoiceOption,
} from '@/lib/types/composer'

// =============================================================================
// Chat list / details
// =============================================================================

export interface AssistantChatSummary {
  id: string
  title: string
  created_at: string
  updated_at: string
  is_running: boolean
}

// GET /assistant/chats — user-scoped, cursor-paginated. No folders (unlike the
// legacy /chats list), no workflow_id.
export interface AssistantChatListItem {
  id: string
  title: string
  created_at: string
  updated_at: string
  is_running: boolean
}

export interface AssistantChatListResponse {
  items: AssistantChatListItem[]
  // ISO `updated_at` of the last item; pass back as `cursor`. null = end.
  next_cursor: string | null
}

// Pagination cursor for intra-chat message history. `has_more` ⇒ older messages
// exist; `next_before` is the opaque cursor to fetch them (pass verbatim to
// getMessages). Absent on the legacy full-transcript response (messages_limit
// omitted), where the FE treats it as { has_more: false, next_before: null }.
export interface MessagesPage {
  has_more: boolean
  next_before: string | null
}

// GET /assistant/chat/{id}  (optionally ?messages_limit=N for the latest N)
export interface AssistantChatDetails {
  id: string
  title: string
  running_id: string | null
  // Rehydrated open HITL question (Redis sentinel + audit row, outcome 'pending').
  pending_user_input_request?: UserInputRequest | null
  created_at: string
  updated_at: string
  // Latest `messages_limit` messages (chronological) when paginated; the full
  // transcript otherwise.
  messages: ComposerMessage[]
  // Present only when messages_limit was sent.
  messages_page?: MessagesPage
}

// GET /assistant/chat/{id}/messages?before=<cursor>&limit=N — the page of
// messages immediately OLDER than the cursor (chronological / ascending).
export interface AssistantMessagesResponse {
  messages: ComposerMessage[]
  messages_page: MessagesPage
}

// =============================================================================
// Request / response envelopes  (note: `chat_id`, NOT `composer_chat_id`)
// =============================================================================

export interface AssistantSendMessageRequest {
  // REQUIRED. Single text string (text-only v1 — no multimodal messages[]).
  message: string
  // OPTIONAL — omit to start a new chat; pass to continue.
  chat_id?: string
  // OPTIONAL — falls back to the org default composer LLM when omitted.
  llm?: ComposerLLMConfig
}

export interface AssistantChatResponse {
  status: 'running'
  chat_id: string
  run_id: string
  thread_id: string
  stream_url: string
}

// Resume returns a FRESH run_id + stream_url (LangGraph resume = new SSE channel).
export interface AssistantResumeResponse {
  status: 'resuming'
  chat_id: string
  run_id: string
  thread_id: string
  stream_url: string
}

// GET /assistant/chat/{id}/status — drives load/refocus reconnect branching.
export interface AssistantStatusResponse {
  chat_id: string
  is_running: boolean
  // true when the run is paused on an open HITL question.
  awaiting_input: boolean
  pending_request_id: string | null
  running_id: string | null
  run_status: {
    run_id: string
    status: 'running' | 'completed' | 'error' | 'cancelled' | 'interrupted'
    thread_id: string
    updated_at: string
  } | null
}

export interface AssistantCancelResponse {
  status: 'cancelled'
  chat_id: string
  run_id: string
}

export interface AssistantDeleteResponse {
  status: 'deleted'
  chat_id: string
  permanent: boolean
}

// =============================================================================
// SSE events
// =============================================================================
// The assistant stream uses the SAME transport + the SAME generic event shapes
// as composer, MINUS the workflow-only events (workflow_change / workflow_sync /
// subagent_start / the legacy workflow `interrupt` gate). The two events whose
// payloads differ from composer get their own assistant shapes below.

export interface AssistantMetadataEvent {
  type: 'metadata'
  data: {
    // Only run_id is contractually guaranteed (brief §3/§4 document the seed as
    // "{run_id, …}"); the rest are best-effort.
    run_id: string
    thread_id?: string
    workflow_type?: 'assistant'
    timestamp?: string
  }
}

// Soft nudge the agent may emit after repeated failures (brief §3). Optional to
// surface — the store currently treats it as a no-op, but modeling it keeps the
// frame from silently falling through the SSE switch.
export interface AssistantGuidanceEvent {
  type: 'guidance'
  data?: { message?: string; [key: string]: unknown }
}

export interface AssistantDoneEvent {
  type: 'done'
  data: {
    response: string
    // Additive (2026-06-26): a failed run can terminate via `done` carrying
    // error:true + error_message + error_code; a successful run carries
    // error_code:null. Missing entirely on older backends => treat as success.
    error?: boolean
    error_message?: string
    error_code?: string | null
    // tool_calls / usage may also be present; not needed by the FE (it reloads
    // the canonical transcript via getChat on `done`).
    [key: string]: unknown
  }
}

export type AssistantSSEEvent =
  | AssistantMetadataEvent
  | ComposerResponseChunkEvent
  | ComposerToolCallEvent
  | ComposerToolResultEvent
  | ComposerUserInputRequestEvent
  | AssistantGuidanceEvent
  | AssistantDoneEvent
  | ComposerErrorEvent
  | ComposerCancelledEvent
  | ComposerRunResumedEvent
  | ComposerHeartbeatEvent
  | ComposerInterruptedEvent
