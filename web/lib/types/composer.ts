// Modified for the self-hosted version of ModuleX.
/**
 * Composer Types
 * Types for the Composer AI assistant feature in workflow builder
 */

import type { Attachment } from '@/lib/attachments/attachment-types'

// =============================================================================
// Message Types
// =============================================================================

/**
 * Optional per-send payload for chat attachments (v1, client-side only).
 * `apiMessage` is the full request text (typed text + folded attachment
 * contents via foldAttachmentsIntoMessage); `message` stays the display
 * text on the optimistic bubble. The request interfaces themselves are
 * unchanged — the backend still receives a single text `message`.
 */
export interface ComposerSendOptions {
  apiMessage?: string
  attachments?: Attachment[]
}

export interface TextContentBlock {
  type: 'text'
  text: string
}

export interface ToolCallContentBlock {
  type: 'tool_call'
  tool: string
  input: Record<string, unknown>
  timestamp: string
  tool_call_id: string
}

export interface ToolResultContentBlock {
  type: 'tool_result'
  tool: string
  output: Record<string, unknown>
  timestamp: string
  tool_call_id: string
}

// HITL content blocks — see the dedicated HITL section below for UserInputRequest / UserInputResponse.
// These two block variants persist a mid-turn agent question and the user's answer in chat history.
export interface UserInputRequestContentBlock {
  type: 'user_input_request'
  request: UserInputRequest
  answered: boolean
}

export interface UserInputResponseContentBlock {
  type: 'user_input_response'
  response: UserInputResponse
  request_id: string
}

export type ContentBlock =
  | TextContentBlock
  | ToolCallContentBlock
  | ToolResultContentBlock
  | UserInputRequestContentBlock
  | UserInputResponseContentBlock

export interface ThinkingBlock {
  reasoning: string
  steps: string[]
}

// =============================================================================
// Tool Call Types (for streaming state)
// =============================================================================

export type ToolCallStatus = 'pending' | 'running' | 'completed' | 'error'

export interface ComposerToolCall {
  id: string
  tool: string
  input: Record<string, unknown>
  output?: Record<string, unknown>
  status: ToolCallStatus
  timestamp: string
}

export interface WorkflowChangeAction {
  action: 'add_node' | 'update_node' | 'delete_node' | 'add_edge' | 'delete_edge'
  node_id?: string
  node_type?: string
  from?: string
  to?: string
  details?: string
}

export interface WorkflowChangeBlock {
  type: 'applied'
  changes_made: string[]
  has_pending_changes: boolean
}

export interface ComposerMessage {
  id: string
  role: 'human' | 'ai' | 'system'
  content: ContentBlock[]
  // CLIENT-ONLY (v1 attachments): chips shown on the optimistic user turn.
  // The backend neither accepts nor returns attachments yet — history
  // reloads lose them (accepted gap; the future object-storage backend
  // adds a persisted equivalent).
  attachments?: Attachment[]
  thinking?: ThinkingBlock | null
  workflow_changes?: WorkflowChangeBlock | null
  run_id?: string | null
  // 'interrupted' is set by the backend on AI messages whose run was paused
  // by a HITL interrupt(). The renderer uses it to flag orphan tool_calls
  // (no tool_result will ever arrive on that run) so they don't spin forever.
  running_status?: 'running' | 'completed' | 'error' | 'cancelled' | 'interrupted' | null
  // Client-set on a failed run (running_status:'error') from the terminal SSE
  // event's error_code; drives the Retry affordance. Not persisted by the API.
  error_code?: string | null
  created_at: string
}

// =============================================================================
// Chat Types
// =============================================================================

export interface ComposerChatSummary {
  id: string
  title: string
  created_at: string
  updated_at: string
  is_running: boolean
}

export interface ComposerChatDetails {
  id: string
  // Track B: null means the chat is currently unfocused (workflow-independent).
  // The chat can still reference + touch workflows via touched_workflow_ids.
  workflow_id: string | null
  // Track B: every workflow this chat has touched, sorted by last_accessed_at
  // DESC. Multi-workflow UI keys off this; the smoke tier just stores it.
  touched_workflow_ids: string[]
  title: string
  running_id: string | null
  has_pending_changes: boolean
  created_at: string
  updated_at: string
  messages: ComposerMessage[]
  // Present (non-null) when a HITL question is still answerable per the Redis
  // sentinel + audit row. FE rehydrates the widget on chat load from this.
  // See backend response §1.1 — joined from composer_interrupt_audit where
  // outcome == 'pending'.
  pending_user_input_request?: UserInputRequest | null
}

// User-scoped list item returned by GET /composer/chats (Track B). Chats are
// no longer workflow-scoped — this is the requester's full chat list across
// their org, irrespective of focused workflow.
export interface ComposerChatListItem {
  id: string
  workflow_id: string | null
  title: string
  created_at: string
  updated_at: string
  is_running: boolean
}

export interface ComposerChatListResponse {
  items: ComposerChatListItem[]
  // Pass back as `cursor` query param on the next page. Null means no more pages.
  // Currently an ISO timestamp string (the last item's updated_at).
  next_cursor: string | null
}

// =============================================================================
// LLM Config (for model selection in composer)
// =============================================================================

export interface ComposerLLMConfig {
  integration_name: string
  provider_id: string
  model_id: string
  credential_id?: string
}

// =============================================================================
// API Request Types
// =============================================================================

export interface ComposerSendMessageRequest {
  workflow_id?: string
  composer_chat_id?: string
  message: string
  llm?: ComposerLLMConfig
}

// =============================================================================
// API Response Types
// =============================================================================

export interface ComposerChatResponse {
  status: 'running'
  composer_chat_id: string
  // Track B: null when the chat is unfocused (POST /composer/chat with no
  // workflow_id, or continuation of an unfocused chat).
  workflow_id: string | null
  run_id: string
  thread_id: string
  stream_url: string
}

// Resume endpoint returns a fresh run_id + stream_url because the resumed
// agent execution is a new SSE channel (LangGraph 1.x: resume = fresh stream).
// FE must close the previous EventSource and open a new one against new_run_id.
export interface ComposerResumeResponse {
  status: 'resuming'
  composer_chat_id: string
  run_id: string
  thread_id: string
  stream_url: string
}

export interface WorkflowSyncData {
  workflow_id: string
  edit_version: number
  workflow: {
    nodes: Array<{
      id: string
      type: string
      name: string
      description?: string
      enabled: boolean
      x: number
      y: number
      config: Record<string, unknown>
      [key: string]: unknown
    }>
    edges: Array<{
      source: string
      target?: string
      sourceHandle?: string
      edge_type?: string
      condition?: Record<string, unknown>
      route_map?: Record<string, string>
    }>
    metadata?: {
      name?: string
      description?: string
      version?: string
      tags?: string[]
    }
    state_schema?: Record<string, unknown>
  }
  input?: Record<
    string,
    {
      value: unknown
      type: 'string' | 'integer' | 'number' | 'boolean' | 'array' | 'object'
    }
  >
}

export interface ComposerSaveResponse {
  status: 'saved'
  workflow_id: string
  workflow_name: string
  message: string
  workflow_sync?: WorkflowSyncData
}

export interface ComposerRevertResponse {
  status: 'reverted'
  workflow_id: string
  workflow_name: string
  message: string
  workflow_sync?: WorkflowSyncData
}

export interface ComposerStatusResponse {
  composer_chat_id: string
  // Track B: null for unfocused chats.
  workflow_id: string | null
  // false when the run is paused on an interrupt (Redis status 'interrupted');
  // load-bearing — the FE gates SSE reconnect on this to avoid replaying a
  // parked run. HITL rehydrate is canonical via getChat.pending_user_input_request.
  is_running: boolean
  running_id: string | null
  run_status: {
    run_id: string
    status: 'running' | 'completed' | 'error' | 'cancelled' | 'interrupted'
    thread_id: string
    updated_at: string
  } | null
}

// Response from PATCH /composer/chat/{id}/focus — the only way to change
// the focused workflow on a chat. User-typed @mentions in messages may
// surface other workflows (Track C) but do not move focus.
export interface ComposerFocusResponse {
  composer_chat_id: string
  workflow_id: string | null
  updated_at: string
}

export interface ComposerCancelResponse {
  status: 'cancelled'
  composer_chat_id: string
  run_id: string
}

export interface ComposerDeleteResponse {
  status: 'deleted'
  composer_chat_id: string
  permanent: boolean
}

// =============================================================================
// SSE Event Types
// =============================================================================

export interface ComposerMetadataEvent {
  type: 'metadata'
  data: {
    run_id: string
    thread_id: string
    workflow_id: string
    workflow_type: 'composer'
    timestamp: string
  }
}

export interface ComposerToolCallEvent {
  type: 'tool_call'
  data: {
    tool: string
    input: Record<string, unknown>
    timestamp: string
    tool_call_id?: string
  }
}

export interface ComposerToolResultEvent {
  type: 'tool_result'
  data: {
    tool: string
    output: Record<string, unknown>
    timestamp: string
    tool_call_id?: string
  }
}

export interface ComposerWorkflowChangeEvent {
  type: 'workflow_change'
  data: {
    type: 'applied'
    workflow_id: string
    edit_version: number
    changes_made: WorkflowChangeAction[]
    has_pending_changes: boolean
    workflow: {
      nodes: Array<{
        id: string
        type: string
        name: string
        description?: string
        enabled: boolean
        x: number
        y: number
        config: Record<string, unknown>
        [key: string]: unknown
      }>
      edges: Array<{
        source: string
        target?: string
        sourceHandle?: string
        edge_type?: string
        condition?: Record<string, unknown>
        route_map?: Record<string, string>
      }>
      metadata?: {
        name?: string
        description?: string
        version?: string
        tags?: string[]
      }
      state_schema?: Record<string, unknown>
    }
    input?: Record<
      string,
      {
        value: unknown
        type: 'string' | 'integer' | 'number' | 'boolean' | 'array' | 'object'
      }
    >
  }
}

export interface ResponseChunkPart {
  type: string
  text: string
  index: number
}

export interface ComposerResponseChunkEvent {
  type: 'response_chunk'
  data: {
    chunk: string | ResponseChunkPart[]
  }
}

export interface ComposerWorkflowSyncEvent {
  type: 'workflow_sync'
  data: {
    workflow_id: string
    edit_version: number
    changes_made: string[]
    workflow: {
      nodes: Array<{
        id: string
        type: string
        name: string
        description?: string
        enabled: boolean
        x: number
        y: number
        config: Record<string, unknown>
        [key: string]: unknown
      }>
      edges: Array<{
        source: string
        target?: string
        sourceHandle?: string
        edge_type?: string
        condition?: Record<string, unknown>
        route_map?: Record<string, string>
      }>
      metadata?: {
        name?: string
        description?: string
        version?: string
        tags?: string[]
      }
      state_schema?: Record<string, unknown>
    }
    input?: Record<
      string,
      {
        value: unknown
        type: 'string' | 'integer' | 'number' | 'boolean' | 'array' | 'object'
      }
    >
  }
}

export interface ComposerSubagentStartEvent {
  type: 'subagent_start'
  data: {
    subagent: string
  }
}

export interface ComposerInterruptEvent {
  type: 'interrupt'
  data: {
    message: string
    pending_action: {
      type: string
      node_id?: string
      [key: string]: unknown
    }
  }
}

export interface ComposerDoneEvent {
  type: 'done'
  data: {
    response: string
    has_workflow_changes: boolean
    workflow_changes?: WorkflowChangeBlock
    // Additive (2026-06-26): a failed run can also terminate via `done`, carrying
    // error:true + error_message + error_code. A successful run carries
    // error_code:null. Missing entirely on older backends => treat as success.
    error?: boolean
    error_message?: string
    error_code?: string | null
  }
}

export interface ComposerErrorEvent {
  type: 'error'
  message: string
  // Additive (2026-06-26): machine-readable error code (see lib/chat/error-codes).
  // Absent on older backends => treated as non-retryable `internal`.
  error_code?: string | null
}

export interface ComposerCancelledEvent {
  type: 'cancelled'
  reason: string
}

export interface ComposerRunResumedEvent {
  type: 'run_resumed'
  new_run_id: string
}

// Emitted by the backend during inter-event gaps to keep the SSE alive across
// model-thinking / large-tool-result pauses. Pure keep-alive — handlers must
// treat it as a no-op (do not reset state, append a message, or log an error).
export interface ComposerHeartbeatEvent {
  type: 'heartbeat'
}

// History-only terminal marker appended by the backend on interrupt (NOT pushed
// live). A reconnect's history replay can end with it — treat as a CLEAN
// terminal (close the stream, stop the spinner), never as "Run failed".
export interface ComposerInterruptedEvent {
  type: 'interrupted'
}

// =============================================================================
// HITL: user_input_request / user_input_response (Phase 0)
// Mirrors backend Pydantic discriminated unions in py/app/models/composer_events.py.
// DO NOT confuse with the legacy ComposerInterruptEvent above (line ~369); that
// one is a workflow-side gate ("Action requires confirmation"). This one is a
// mid-turn agent question that resumes the composer run via Command(resume=...).
// =============================================================================

export interface ChoiceOption {
  value: string
  label: string
  description?: string | null
  icon?: string | null
  badge?: string | null
}

export interface SingleChoiceRequest {
  kind: 'single_choice'
  request_id: string
  message: string
  required: boolean
  allow_free_text: boolean
  context?: string | null
  timeout_hint_seconds?: number | null
  options: ChoiceOption[]
}

export interface MultiChoiceRequest {
  kind: 'multi_choice'
  request_id: string
  message: string
  required: boolean
  min_selections: number
  max_selections?: number | null
  options: ChoiceOption[]
}

export interface YesNoRequest {
  kind: 'yes_no'
  request_id: string
  message: string
  required: boolean
  yes_label: string
  no_label: string
  // Optional structured context. The assistant's action-approval gate sends
  // `{ action: 'execute_integration_tool', integration_name, tool_name }` here
  // so the FE can render a distinct Run/Cancel card instead of a plain yes/no.
  context?: Record<string, unknown> | null
}

export interface FreeTextRequest {
  kind: 'free_text'
  request_id: string
  message: string
  required: boolean
  placeholder?: string | null
  multiline: boolean
  min_length: number
  max_length?: number | null
}

export type CredentialAuthType =
  | 'oauth2'
  | 'api_key'
  | 'bearer_token'
  | 'custom'

export interface CredentialAuthOptionField {
  name: string
  type: string
  required?: boolean
  label?: string
  placeholder?: string
}

export interface CredentialAuthOption {
  auth_type: CredentialAuthType
  display_name: string
  fields?: CredentialAuthOptionField[]
  oauth_initiate_endpoint?: string | null
  setup_instructions?: string[]
  test_supported: boolean
}

export interface CredentialRequest {
  kind: 'credential_request'
  request_id: string
  message: string
  required: boolean
  context?: Record<string, unknown> | null
  integration_name: string
  integration_display_name: string
  integration_logo: string | null
  auth_options: CredentialAuthOption[]
  pending_node_name: string | null
}

export type UserInputRequest =
  | SingleChoiceRequest
  | MultiChoiceRequest
  | YesNoRequest
  | FreeTextRequest
  | CredentialRequest

export interface ComposerUserInputRequestEvent {
  type: 'user_input_request'
  data: UserInputRequest
}

export type UserInputResponse =
  | { kind: 'single_choice'; selected_value: string | null; free_text?: string | null }
  | { kind: 'multi_choice'; selected_values: string[] }
  | { kind: 'yes_no'; answer: boolean }
  | { kind: 'free_text'; text: string }
  | {
      kind: 'credential_added'
      credential_id: string
      integration_name: string
      auth_type: CredentialAuthType
    }
  | {
      kind: 'credential_failed'
      integration_name: string
      auth_type: CredentialAuthType | string
      error_code: string
      error_message: string
      retryable: boolean
    }
  | { kind: 'skipped'; reason?: string | null }

export type ComposerSSEEvent =
  | ComposerMetadataEvent
  | ComposerToolCallEvent
  | ComposerToolResultEvent
  | ComposerWorkflowChangeEvent
  | ComposerWorkflowSyncEvent
  | ComposerResponseChunkEvent
  | ComposerSubagentStartEvent
  | ComposerInterruptEvent
  | ComposerUserInputRequestEvent
  | ComposerDoneEvent
  | ComposerErrorEvent
  | ComposerCancelledEvent
  | ComposerRunResumedEvent
  | ComposerHeartbeatEvent
  | ComposerInterruptedEvent

// =============================================================================
// Build Step Types (for UI)
// =============================================================================

export type BuildStepStatus = 'pending' | 'running' | 'completed' | 'error'

export interface BuildStep {
  id: string
  name: string
  status: BuildStepStatus
  description?: string
}

export const DEFAULT_BUILD_STEPS: BuildStep[] = [
  { id: 'plan', name: 'Planning', status: 'pending', description: 'Analyzing requirements' },
  { id: 'skeleton', name: 'Structure', status: 'pending', description: 'Creating workflow skeleton' },
  { id: 'state', name: 'State Fields', status: 'pending', description: 'Adding state schema' },
  { id: 'nodes', name: 'Nodes', status: 'pending', description: 'Adding workflow nodes' },
  { id: 'edges', name: 'Connections', status: 'pending', description: 'Connecting nodes' },
]
