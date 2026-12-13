// Modified for the self-hosted version of ModuleX.
/**
 * Assistant tool-presentation plan.
 *
 * The assistant surface tiers tool calls by prominence (progressive
 * disclosure, modeled on Claude/Perplexity/Cursor agent activity):
 *
 *  - `lookup`  — internal orientation calls (catalog/credential/KB listings).
 *    Consecutive lookups collapse into one muted "Looking that up…" row.
 *  - `action`  — `execute_integration_tool`: the hero card with integration
 *    branding, a status chip, and a compact human result summary.
 *  - `search`  — `search_knowledge`: searching line + source chips.
 *
 * Tool names are FE-hardcoded because the wire carries no presentation
 * metadata (`tool_call` = `{tool, input, timestamp, tool_call_id}` only —
 * brief 2026-06-10 §4). Unknown tools default to `lookup` so new backend
 * plumbing stays quiet until it's explicitly promoted.
 *
 * Everything here is pure so the streaming/approval edge cases stay unit
 * testable (bun:test). The composer imports below are type-only on purpose —
 * they erase at compile time, keeping client component modules out of the
 * test runtime.
 */

import type { ProcessedBlock } from '@/components/composer/composer-message'
import type { ComposerStatusKind } from '@/components/composer/ui'
import type {
  ToolCallContentBlock,
  ToolResultContentBlock,
} from '@/lib/types/composer'

// =============================================================================
// Tier map
// =============================================================================

export type AssistantToolTier = 'lookup' | 'action' | 'search'

const TOOL_TIERS: Record<string, AssistantToolTier> = {
  execute_integration_tool: 'action',
  search_knowledge: 'search',
  get_available_integrations: 'lookup',
  get_integration_details: 'lookup',
  get_organization_credentials: 'lookup',
  list_knowledge_bases: 'lookup',
}

export function assistantToolTier(tool: string): AssistantToolTier {
  return TOOL_TIERS[tool] ?? 'lookup'
}

/**
 * How a result-less ("orphan") tool call settled, so the renderer can stop
 * spinning once it can never resolve:
 *  - `interrupted` — a HITL pause; the row reads "Paused / awaiting your reply".
 *  - `cancelled`   — the user pressed Stop and the backend persisted partial
 *    blocks mid-tool; the row reads "Stopped" (label only — the underlying
 *    running_status stays `cancelled`).
 *  - `null`        — still live; keep the running indicator.
 */
export type ToolOrphanState = 'interrupted' | 'cancelled' | null

// =============================================================================
// Shared helpers
// =============================================================================

function asString(value: unknown): string | null {
  return typeof value === 'string' && value.length > 0 ? value : null
}

function asRecord(value: unknown): Record<string, unknown> | null {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : null
}

export function formatJSON(value: unknown): string {
  try {
    return JSON.stringify(value, null, 2)
  } catch {
    return String(value)
  }
}

function truncate(text: string, max = 100): string {
  const flat = text.replace(/\s+/g, ' ').trim()
  return flat.length > max ? `${flat.slice(0, max - 1)}…` : flat
}

/**
 * The executor's on_tool_error path publishes `{error, success: false}` with
 * no `status` key (it never reaches the tool body that would set one), e.g.
 * on args-schema validation failures. Without this check a crashed call would
 * fall through the status switch and read as a success.
 */
function isErrorEnvelope(output: Record<string, unknown>): boolean {
  if (output.success === false) return true
  return asString(output.error) !== null && !('status' in output)
}

/** Compact `key=value  +n` preview of a params object (mono contexts). */
export function paramsPreview(
  params: Record<string, unknown> | null
): string | null {
  if (!params) return null
  const entries = Object.entries(params)
  if (entries.length === 0) return null
  const [k, v] = entries[0]
  const val =
    typeof v === 'string' ? v : v == null ? '∅' : typeof v === 'object' ? '{…}' : String(v)
  const trimmed = val.length > 48 ? `${val.slice(0, 45)}…` : val
  const more = entries.length > 1 ? `  +${entries.length - 1}` : ''
  return `${k}=${trimmed}${more}`
}

// =============================================================================
// execute_integration_tool — action view
// =============================================================================

/**
 * The five documented `output.status` values (brief §6.1). Anything else is
 * treated as a successful result rather than crashing the card.
 */
export type ExecuteOutcome =
  | 'ok'
  | 'cancelled'
  | 'needs_credential'
  | 'error'

export interface ActionView {
  integrationName: string
  toolName: string
  params: Record<string, unknown> | null
  status: ComposerStatusKind
  chipLabel: string
  /** Human one-liner under the title (Inter, not mono). */
  summary: string | null
  /** Mono `key=value` preview, shown while the call is in flight. */
  paramsPreview: string | null
  isError: boolean
}

function errorDetail(output: Record<string, unknown>): string | null {
  const detail =
    asString(output.error) ??
    asString(output.message) ??
    asString(output.detail) ??
    asString(asRecord(output.error)?.message)
  return detail ? truncate(detail) : null
}

/**
 * Best-effort human summary for a successful result. The contract documents
 * no payload fields for `status: "ok"` (see brief gaps), so this scans common
 * envelope shapes and degrades to null (the chip alone then carries state).
 */
const COUNTABLE_KEYS = [
  'result',
  'results',
  'data',
  'items',
  'records',
  'rows',
  'matches',
  'documents',
  'files',
  'messages',
  'issues',
  'repositories',
  'channels',
]

export function summarizeOkOutput(
  output: Record<string, unknown>
): string | null {
  const countLine = (n: number) => `${n} ${n === 1 ? 'item' : 'items'}`

  const total = output.total ?? output.count
  if (typeof total === 'number' && Number.isFinite(total)) return countLine(total)

  for (const scope of [output, asRecord(output.result), asRecord(output.data)]) {
    if (!scope) continue
    for (const key of COUNTABLE_KEYS) {
      const value = scope[key]
      if (Array.isArray(value)) return countLine(value.length)
    }
  }

  const text =
    asString(output.summary) ??
    asString(output.message) ??
    asString(output.result) ??
    asString(output.content)
  return text ? truncate(text) : null
}

export function executeActionView(
  toolCall: ToolCallContentBlock,
  toolResult: ToolResultContentBlock | undefined,
  orphan: ToolOrphanState
): ActionView {
  const input = asRecord(toolCall.input) ?? {}
  const integrationName = asString(input.integration_name) ?? 'integration'
  const toolName = asString(input.tool_name) ?? toolCall.tool
  const params = asRecord(input.parameters)

  const base = {
    integrationName,
    toolName,
    params,
    paramsPreview: paramsPreview(params),
    isError: false,
  }

  if (toolResult) {
    const output = asRecord(toolResult.output) ?? {}
    if (isErrorEnvelope(output)) {
      return {
        ...base,
        status: 'failed',
        chipLabel: 'Failed',
        summary: errorDetail(output) ?? 'The action failed',
        isError: true,
      }
    }
    switch (asString(output.status) as ExecuteOutcome | null) {
      case 'cancelled':
        return { ...base, status: 'cancelled', chipLabel: 'Cancelled', summary: 'Not run' }
      case 'needs_credential':
        // A credential card always follows this result (brief §5.3) — render
        // as a paused step in the same amber family so the two read as one
        // connect → retry flow, not as a failure. Chip stays a single-word
        // token (mono badge); the summary carries the specifics.
        return {
          ...base,
          status: 'interrupted',
          chipLabel: 'Paused',
          summary: 'Connect your account to continue',
        }
      case 'error':
        return {
          ...base,
          status: 'failed',
          chipLabel: 'Failed',
          summary: errorDetail(output) ?? 'The action failed',
          isError: true,
        }
      case 'ok':
      default:
        return { ...base, status: 'completed', chipLabel: 'Done', summary: summarizeOkOutput(output) }
    }
  }

  if (orphan === 'cancelled') {
    return { ...base, status: 'cancelled', chipLabel: 'Stopped', summary: 'Stopped before finishing' }
  }
  if (orphan === 'interrupted') {
    return { ...base, status: 'interrupted', chipLabel: 'Paused', summary: 'Waiting for your reply' }
  }
  return { ...base, status: 'running', chipLabel: 'Running', summary: null }
}

// =============================================================================
// search_knowledge — search view
// =============================================================================

export interface SearchView {
  status: Extract<ComposerStatusKind, 'running' | 'completed' | 'interrupted' | 'cancelled' | 'failed'>
  label: string
  /** Deduped `matches[].source` values, in first-seen order. */
  sources: string[]
  matchCount: number
}

export function searchKnowledgeView(
  toolResult: ToolResultContentBlock | undefined,
  orphan: ToolOrphanState
): SearchView {
  if (!toolResult) {
    if (orphan === 'cancelled')
      return { status: 'cancelled', label: 'Search stopped', sources: [], matchCount: 0 }
    if (orphan === 'interrupted')
      return { status: 'interrupted', label: 'Search paused', sources: [], matchCount: 0 }
    return { status: 'running', label: 'Searching your knowledge base…', sources: [], matchCount: 0 }
  }

  const output = asRecord(toolResult.output) ?? {}
  // A failed search must not read as "no matching documents" — the tool
  // returns {status:'error'} on bad input / search-service failures, and the
  // executor's crash envelope carries no status at all.
  if (asString(output.status) === 'error' || isErrorEnvelope(output)) {
    return { status: 'failed', label: 'Search failed', sources: [], matchCount: 0 }
  }
  const matches = Array.isArray(output.matches)
    ? (output.matches as unknown[])
    : []
  const sources = Array.from(
    new Set(
      matches
        .map((m) => asString(asRecord(m)?.source))
        .filter((s): s is string => s !== null)
    )
  )

  return {
    status: 'completed',
    label: matches.length > 0 ? 'Searched your knowledge base' : 'No matching documents',
    sources,
    matchCount: matches.length,
  }
}

/** Chip text for a source: basename of a path/URL, full string as fallback. */
export function sourceDisplayName(source: string): string {
  const basename = source.replace(/[/\\]+$/, '').split(/[/\\]/).pop()
  return basename && basename.length > 0 ? basename : source
}

// =============================================================================
// lookup tier — grouped "working" row
// =============================================================================

interface LookupCopy {
  active: string
  done: string
}

const LOOKUP_COPY: Record<string, LookupCopy> = {
  get_available_integrations: {
    active: 'Browsing available integrations',
    done: 'Browsed available integrations',
  },
  get_integration_details: {
    active: 'Reading integration details',
    done: 'Read integration details',
  },
  get_organization_credentials: {
    active: 'Checking connected accounts',
    done: 'Checked connected accounts',
  },
  list_knowledge_bases: {
    active: 'Checking your knowledge bases',
    done: 'Checked your knowledge bases',
  },
}

export function lookupItemLabel(tool: string, done: boolean): string {
  const copy = LOOKUP_COPY[tool]
  if (copy) return done ? copy.done : copy.active
  const humanized = tool.replace(/_/g, ' ')
  return humanized.charAt(0).toUpperCase() + humanized.slice(1)
}

export interface AssistantLookupItem {
  toolCall: ToolCallContentBlock
  toolResult?: ToolResultContentBlock
  status: Extract<ComposerStatusKind, 'running' | 'completed' | 'interrupted' | 'cancelled'>
  label: string
}

function lookupGroupLabel(items: AssistantLookupItem[], running: boolean): string {
  if (running) {
    return items.length === 1 ? `${items[0].label}…` : 'Looking that up…'
  }
  if (items.every((item) => item.toolResult)) {
    return items.length === 1 ? items[0].label : 'Gathered context'
  }
  if (items.some((item) => !item.toolResult && item.status === 'cancelled')) {
    return 'Stopped'
  }
  return 'Paused'
}

// =============================================================================
// Render plan
// =============================================================================

type PassthroughBlock = Exclude<ProcessedBlock, { type: 'tool_group' }>

export type AssistantPlanBlock =
  | PassthroughBlock
  | {
      type: 'action'
      key: string
      toolCall: ToolCallContentBlock
      toolResult?: ToolResultContentBlock
      view: ActionView
    }
  | {
      type: 'search'
      key: string
      toolCall: ToolCallContentBlock
      toolResult?: ToolResultContentBlock
      view: SearchView
    }
  | {
      type: 'lookups'
      key: string
      items: AssistantLookupItem[]
      running: boolean
      label: string
    }

function isExecuteApprovalRequest(
  block: Extract<ProcessedBlock, { type: 'user_input_request' }>,
  integrationName: string,
  toolName: string
): boolean {
  const request = block.block.request
  if (request.kind !== 'yes_no') return false
  const ctx = asRecord(request.context)
  return (
    ctx?.action === 'execute_integration_tool' &&
    ctx.integration_name === integrationName &&
    ctx.tool_name === toolName
  )
}

/**
 * Find the write-approval gate for an execute call that has no result yet.
 *
 * The gate is an interrupt() INSIDE execute_integration_tool: on resume the
 * backend re-executes the tool and mints a NEW tool_call_id, so the original
 * call never receives a result — it is a permanent artifact of the gate, in
 * this message or (after rehydration splits the turn) on its own. Whenever a
 * matching approval request exists after the orphan, the Tier-3 approval card
 * + its response echo are the action's UI and the re-fired call carries the
 * execution card; the orphan is suppressed in every gate state, pending or
 * answered.
 */
function findApprovalGate(
  blocks: ProcessedBlock[],
  fromIndex: number,
  integrationName: string,
  toolName: string,
  claimed: Set<number>
): boolean {
  for (let i = fromIndex + 1; i < blocks.length; i++) {
    const block = blocks[i]
    if (block.type !== 'user_input_request' || claimed.has(i)) continue
    if (!isExecuteApprovalRequest(block, integrationName, toolName)) continue
    claimed.add(i)
    return true
  }
  return false
}

export interface AssistantPlanOptions {
  /**
   * True when the message's run already reached a terminal state (anything but
   * `running`). Orphan tool calls on such messages can never resolve — render
   * them paused instead of spinning forever (backend persists partial blocks
   * when a run dies mid-tool).
   */
  terminal?: boolean
}

export function planAssistantBlocks(
  blocks: ProcessedBlock[],
  options: AssistantPlanOptions = {}
): AssistantPlanBlock[] {
  const plan: AssistantPlanBlock[] = []
  const claimedApprovals = new Set<number>()

  for (let i = 0; i < blocks.length; i++) {
    const block = blocks[i]

    if (block.type !== 'tool_group') {
      plan.push(block)
      continue
    }

    const { toolCall, toolResult } = block.group
    // Orphan precedence: an explicit stop wins over a HITL pause, and either
    // beats the generic terminal fallback (used for error/failed dead runs,
    // which processContent doesn't flag). null keeps the live running state.
    const orphan: ToolOrphanState = toolResult
      ? null
      : block.stopped
        ? 'cancelled'
        : block.interrupted
          ? 'interrupted'
          : options.terminal
            ? 'interrupted'
            : null
    const tier = assistantToolTier(toolCall.tool)

    if (tier === 'action') {
      const input = asRecord(toolCall.input) ?? {}
      const integrationName = asString(input.integration_name) ?? 'integration'
      const toolName = asString(input.tool_name) ?? toolCall.tool
      if (
        !toolResult &&
        findApprovalGate(blocks, i, integrationName, toolName, claimedApprovals)
      ) {
        continue
      }
      plan.push({
        type: 'action',
        key: toolCall.tool_call_id,
        toolCall,
        toolResult,
        view: executeActionView(toolCall, toolResult, orphan),
      })
      continue
    }

    if (tier === 'search') {
      plan.push({
        type: 'search',
        key: toolCall.tool_call_id,
        toolCall,
        toolResult,
        view: searchKnowledgeView(toolResult, orphan),
      })
      continue
    }

    const item: AssistantLookupItem = {
      toolCall,
      toolResult,
      status: toolResult ? 'completed' : (orphan ?? 'running'),
      label: lookupItemLabel(toolCall.tool, !!toolResult),
    }
    const last = plan[plan.length - 1]
    if (last && last.type === 'lookups') {
      last.items.push(item)
    } else {
      plan.push({
        type: 'lookups',
        key: toolCall.tool_call_id,
        items: [item],
        running: false,
        label: '',
      })
    }
  }

  for (const block of plan) {
    if (block.type !== 'lookups') continue
    block.running = block.items.some((item) => !item.toolResult && item.status === 'running')
    block.label = lookupGroupLabel(block.items, block.running)
  }

  return plan
}
