// Modified for the self-hosted version of ModuleX.
import { describe, expect, test } from 'bun:test'

import type { ProcessedBlock } from '@/components/composer/composer-message'
import type {
  ToolCallContentBlock,
  ToolResultContentBlock,
  UserInputRequest,
  UserInputResponse,
} from '@/lib/types/composer'
import {
  assistantToolTier,
  executeActionView,
  lookupItemLabel,
  paramsPreview,
  planAssistantBlocks,
  searchKnowledgeView,
  sourceDisplayName,
  summarizeOkOutput,
} from './tool-presentation'

// -----------------------------------------------------------------------------
// Builders
// -----------------------------------------------------------------------------

let idSeq = 0

function call(
  tool: string,
  input: Record<string, unknown> = {},
  toolCallId = `tc-${++idSeq}`
): ToolCallContentBlock {
  return { type: 'tool_call', tool, input, timestamp: 't', tool_call_id: toolCallId }
}

function result(
  toolCall: ToolCallContentBlock,
  output: Record<string, unknown>
): ToolResultContentBlock {
  return {
    type: 'tool_result',
    tool: toolCall.tool,
    output,
    timestamp: 't',
    tool_call_id: toolCall.tool_call_id,
  }
}

function group(
  toolCall: ToolCallContentBlock,
  toolResult?: ToolResultContentBlock,
  interrupted?: boolean,
  stopped?: boolean
): ProcessedBlock {
  return { type: 'tool_group', group: { toolCall, toolResult }, interrupted, stopped }
}

function text(t: string): ProcessedBlock {
  return { type: 'text', text: t }
}

function approvalRequest(
  integrationName: string,
  toolName: string,
  answered: boolean,
  requestId = `rq-${++idSeq}`
): ProcessedBlock {
  const request: UserInputRequest = {
    kind: 'yes_no',
    request_id: requestId,
    message: 'Run it?',
    required: true,
    yes_label: 'Run',
    no_label: 'Cancel',
    context: {
      action: 'execute_integration_tool',
      integration_name: integrationName,
      tool_name: toolName,
    },
  }
  return { type: 'user_input_request', block: { type: 'user_input_request', request, answered } }
}

function approvalResponse(requestId: string, response: UserInputResponse): ProcessedBlock {
  return {
    type: 'user_input_response',
    block: { type: 'user_input_response', response, request_id: requestId },
  }
}

const EXECUTE_INPUT = {
  integration_name: 'github',
  tool_name: 'create_issue',
  parameters: { title: 'Bug' },
}

// -----------------------------------------------------------------------------
// Tier map
// -----------------------------------------------------------------------------

describe('assistantToolTier', () => {
  test('maps the documented tools', () => {
    expect(assistantToolTier('execute_integration_tool')).toBe('action')
    expect(assistantToolTier('search_knowledge')).toBe('search')
    for (const tool of [
      'get_available_integrations',
      'get_integration_details',
      'get_organization_credentials',
      'list_knowledge_bases',
    ]) {
      expect(assistantToolTier(tool)).toBe('lookup')
    }
  })

  test('unknown tools stay quiet (lookup tier)', () => {
    expect(assistantToolTier('some_future_tool')).toBe('lookup')
  })
})

// -----------------------------------------------------------------------------
// Lookup grouping
// -----------------------------------------------------------------------------

describe('planAssistantBlocks — lookup grouping', () => {
  test('merges consecutive lookups into one row', () => {
    const a = call('get_available_integrations')
    const b = call('get_integration_details')
    const plan = planAssistantBlocks([group(a, result(a, {})), group(b)])
    expect(plan).toHaveLength(1)
    const lookups = plan[0]
    if (lookups.type !== 'lookups') throw new Error('expected lookups block')
    expect(lookups.items).toHaveLength(2)
    expect(lookups.key).toBe(a.tool_call_id)
    expect(lookups.running).toBe(true)
    expect(lookups.label).toBe('Looking that up…')
  })

  test('text between lookups breaks the group', () => {
    const a = call('get_available_integrations')
    const b = call('list_knowledge_bases')
    const plan = planAssistantBlocks([
      group(a, result(a, {})),
      text('Here is what I found.'),
      group(b, result(b, {})),
    ])
    expect(plan.map((p) => p.type)).toEqual(['lookups', 'text', 'lookups'])
  })

  test('a completed singleton uses its own past-tense label', () => {
    const a = call('list_knowledge_bases')
    const plan = planAssistantBlocks([group(a, result(a, {}))])
    const lookups = plan[0]
    if (lookups.type !== 'lookups') throw new Error('expected lookups block')
    expect(lookups.label).toBe('Checked your knowledge bases')
    expect(lookups.running).toBe(false)
  })

  test('a running singleton uses its active label with ellipsis', () => {
    const a = call('get_organization_credentials')
    const plan = planAssistantBlocks([group(a)])
    const lookups = plan[0]
    if (lookups.type !== 'lookups') throw new Error('expected lookups block')
    expect(lookups.label).toBe('Checking connected accounts…')
  })

  test('a fully completed multi-lookup group reads as gathered context', () => {
    const a = call('get_available_integrations')
    const b = call('get_integration_details')
    const plan = planAssistantBlocks([group(a, result(a, {})), group(b, result(b, {}))])
    const lookups = plan[0]
    if (lookups.type !== 'lookups') throw new Error('expected lookups block')
    expect(lookups.label).toBe('Gathered context')
  })

  test('unknown tools join the lookup group with a humanized label', () => {
    const a = call('inspect_workspace_settings')
    const plan = planAssistantBlocks([group(a)])
    const lookups = plan[0]
    if (lookups.type !== 'lookups') throw new Error('expected lookups block')
    expect(lookups.items[0].label).toBe('Inspect workspace settings')
  })

  test('interrupted orphan lookups read as paused, not running', () => {
    const a = call('get_integration_details')
    const plan = planAssistantBlocks([group(a, undefined, true)])
    const lookups = plan[0]
    if (lookups.type !== 'lookups') throw new Error('expected lookups block')
    expect(lookups.running).toBe(false)
    expect(lookups.label).toBe('Paused')
    expect(lookups.items[0].status).toBe('interrupted')
  })
})

// -----------------------------------------------------------------------------
// Approval gate folding
// -----------------------------------------------------------------------------

describe('planAssistantBlocks — write-approval gate', () => {
  // The gate is an interrupt() INSIDE execute_integration_tool: on resume the
  // backend re-executes the tool under a NEW tool_call_id, so the gated call
  // never gets a result. It must be suppressed in every gate state.

  test('suppresses the action card while approval is pending', () => {
    const exec = call('execute_integration_tool', EXECUTE_INPUT)
    const plan = planAssistantBlocks([
      group(exec, undefined, true),
      approvalRequest('github', 'create_issue', false),
    ])
    expect(plan.map((p) => p.type)).toEqual(['user_input_request'])
  })

  test('real wire shape: approved gate + re-fired call yields exactly one action card', () => {
    const gated = call('execute_integration_tool', EXECUTE_INPUT)
    const refired = call('execute_integration_tool', EXECUTE_INPUT)
    const plan = planAssistantBlocks([
      group(gated, undefined, true),
      approvalRequest('github', 'create_issue', true, 'rq-yes'),
      approvalResponse('rq-yes', { kind: 'yes_no', answer: true }),
      group(refired, result(refired, { status: 'ok' })),
    ])
    const actions = plan.filter((p) => p.type === 'action')
    expect(actions).toHaveLength(1)
    if (actions[0].type !== 'action') throw new Error('expected action block')
    expect(actions[0].key).toBe(refired.tool_call_id)
    expect(actions[0].view.status).toBe('completed')
  })

  test('rehydrated split message (gated call + answered approval alone) renders no action card', () => {
    const gated = call('execute_integration_tool', EXECUTE_INPUT)
    const plan = planAssistantBlocks([
      group(gated, undefined, true),
      approvalRequest('github', 'create_issue', true, 'rq-yes'),
      approvalResponse('rq-yes', { kind: 'yes_no', answer: true }),
    ])
    expect(plan.filter((p) => p.type === 'action')).toHaveLength(0)
  })

  test('declined gate: the suppressed call leaves only the re-fired cancelled result card', () => {
    const gated = call('execute_integration_tool', EXECUTE_INPUT)
    const refired = call('execute_integration_tool', EXECUTE_INPUT)
    const plan = planAssistantBlocks([
      group(gated, undefined, true),
      approvalRequest('github', 'create_issue', true, 'rq-no'),
      approvalResponse('rq-no', { kind: 'yes_no', answer: false }),
      group(refired, result(refired, { status: 'cancelled' })),
    ])
    const actions = plan.filter((p) => p.type === 'action')
    expect(actions).toHaveLength(1)
    if (actions[0].type !== 'action') throw new Error('expected action block')
    expect(actions[0].view.status).toBe('cancelled')
    expect(actions[0].view.summary).toBe('Not run')
  })

  test('one gate suppresses only one orphan call', () => {
    const first = call('execute_integration_tool', EXECUTE_INPUT)
    const second = call('execute_integration_tool', EXECUTE_INPUT)
    const plan = planAssistantBlocks([
      group(first, undefined, true),
      group(second),
      approvalRequest('github', 'create_issue', false),
    ])
    const actions = plan.filter((p) => p.type === 'action')
    expect(actions).toHaveLength(1)
    if (actions[0].type !== 'action') throw new Error('expected action block')
    expect(actions[0].key).toBe(second.tool_call_id)
  })

  test('an interrupted call with no matching approval shows as paused', () => {
    const exec = call('execute_integration_tool', EXECUTE_INPUT)
    const plan = planAssistantBlocks([group(exec, undefined, true)])
    const action = plan[0]
    if (action.type !== 'action') throw new Error('expected action block')
    expect(action.view.status).toBe('interrupted')
    expect(action.view.chipLabel).toBe('Paused')
  })

  test('a resolved call ignores the approval question that preceded its result', () => {
    const exec = call('execute_integration_tool', EXECUTE_INPUT)
    const plan = planAssistantBlocks([
      group(exec, result(exec, { status: 'ok' })),
      approvalRequest('github', 'create_issue', true),
    ])
    const action = plan[0]
    if (action.type !== 'action') throw new Error('expected action block')
    expect(action.view.status).toBe('completed')
  })
})

describe('planAssistantBlocks — terminal messages', () => {
  test('orphan calls on a dead run render paused, never spinning', () => {
    const exec = call('execute_integration_tool', EXECUTE_INPUT)
    const lookup = call('get_available_integrations')
    const search = call('search_knowledge')
    const plan = planAssistantBlocks(
      [group(exec), group(lookup), group(search)],
      { terminal: true }
    )
    const [action, lookups, searchBlock] = plan
    if (action.type !== 'action') throw new Error('expected action block')
    expect(action.view.status).toBe('interrupted')
    if (lookups.type !== 'lookups') throw new Error('expected lookups block')
    expect(lookups.running).toBe(false)
    expect(lookups.label).toBe('Paused')
    if (searchBlock.type !== 'search') throw new Error('expected search block')
    expect(searchBlock.view.status).toBe('interrupted')
  })

  test('live messages keep their running states', () => {
    const exec = call('execute_integration_tool', EXECUTE_INPUT)
    const plan = planAssistantBlocks([group(exec)], { terminal: false })
    const action = plan[0]
    if (action.type !== 'action') throw new Error('expected action block')
    expect(action.view.status).toBe('running')
  })

  test('stopped orphans (running_status cancelled) read as "Stopped", not paused', () => {
    // processContent flags result-less blocks on a cancelled message; the plan
    // must prefer that over the generic terminal→paused fallback.
    const exec = call('execute_integration_tool', EXECUTE_INPUT)
    const lookup = call('get_available_integrations')
    const search = call('search_knowledge')
    const plan = planAssistantBlocks(
      [
        group(exec, undefined, false, true),
        group(lookup, undefined, false, true),
        group(search, undefined, false, true),
      ],
      { terminal: true }
    )
    const [action, lookups, searchBlock] = plan
    if (action.type !== 'action') throw new Error('expected action block')
    expect(action.view.status).toBe('cancelled')
    expect(action.view.chipLabel).toBe('Stopped')
    if (lookups.type !== 'lookups') throw new Error('expected lookups block')
    expect(lookups.running).toBe(false)
    expect(lookups.label).toBe('Stopped')
    expect(lookups.items[0].status).toBe('cancelled')
    if (searchBlock.type !== 'search') throw new Error('expected search block')
    expect(searchBlock.view.status).toBe('cancelled')
  })

  test('a stop wins over a HITL pause flag on the same orphan block', () => {
    const exec = call('execute_integration_tool', EXECUTE_INPUT)
    const plan = planAssistantBlocks([group(exec, undefined, true, true)], { terminal: true })
    const action = plan[0]
    if (action.type !== 'action') throw new Error('expected action block')
    expect(action.view.status).toBe('cancelled')
  })
})

// -----------------------------------------------------------------------------
// execute_integration_tool view
// -----------------------------------------------------------------------------

describe('executeActionView', () => {
  const exec = call('execute_integration_tool', EXECUTE_INPUT)

  test('reads integration, tool, and params from input', () => {
    const view = executeActionView(exec, undefined, null)
    expect(view.integrationName).toBe('github')
    expect(view.toolName).toBe('create_issue')
    expect(view.params).toEqual({ title: 'Bug' })
    expect(view.status).toBe('running')
  })

  test('a stopped orphan reads "Stopped", muted (not paused, not failed)', () => {
    const view = executeActionView(exec, undefined, 'cancelled')
    expect(view.status).toBe('cancelled')
    expect(view.chipLabel).toBe('Stopped')
    expect(view.summary).toBe('Stopped before finishing')
    expect(view.isError).toBe(false)
  })

  test('needs_credential renders as a paused step pointing at the credential card', () => {
    const view = executeActionView(exec, result(exec, { status: 'needs_credential' }), null)
    expect(view.status).toBe('interrupted')
    expect(view.chipLabel).toBe('Paused')
    expect(view.summary).toBe('Connect your account to continue')
    expect(view.isError).toBe(false)
  })

  test('errors show the extracted detail', () => {
    const error = executeActionView(
      exec,
      result(exec, { status: 'error', error: 'Repo not found' }),
      null
    )
    expect(error.status).toBe('failed')
    expect(error.summary).toBe('Repo not found')
    expect(error.isError).toBe(true)
  })

  test('the executor crash envelope ({error, success:false}, no status) reads as failed', () => {
    const crashed = executeActionView(
      exec,
      result(exec, { error: 'validation error for create_issue', success: false }),
      null
    )
    expect(crashed.status).toBe('failed')
    expect(crashed.summary).toBe('validation error for create_issue')

    const bareError = executeActionView(exec, result(exec, { error: 'boom' }), null)
    expect(bareError.status).toBe('failed')
  })

  test('a resolved result ignores the orphan hint (a stopped run can still carry a result)', () => {
    const view = executeActionView(exec, result(exec, { status: 'ok' }), 'cancelled')
    expect(view.status).toBe('completed')
  })

  test('an undocumented output status degrades to completed', () => {
    const view = executeActionView(exec, result(exec, { status: 'partial' }), null)
    expect(view.status).toBe('completed')
  })

  test('malformed input falls back to slug placeholders', () => {
    const bad = call('execute_integration_tool', { integration_name: 7 })
    const view = executeActionView(bad, undefined, null)
    expect(view.integrationName).toBe('integration')
    expect(view.toolName).toBe('execute_integration_tool')
    expect(view.params).toBeNull()
  })
})

describe('summarizeOkOutput', () => {
  test('counts top-level and nested arrays', () => {
    expect(summarizeOkOutput({ status: 'ok', result: [1, 2, 3] })).toBe('3 items')
    expect(summarizeOkOutput({ status: 'ok', result: { items: [1] } })).toBe('1 item')
  })

  test('prefers explicit totals', () => {
    expect(summarizeOkOutput({ status: 'ok', total: 42, result: [1] })).toBe('42 items')
  })

  test('falls back to message strings, truncated and flattened', () => {
    expect(summarizeOkOutput({ status: 'ok', message: 'Issue\ncreated' })).toBe('Issue created')
    expect(summarizeOkOutput({ status: 'ok', message: 'x'.repeat(200) })!.length).toBe(100)
  })

  test('returns null when nothing summarizable exists', () => {
    expect(summarizeOkOutput({ status: 'ok' })).toBeNull()
  })
})

// -----------------------------------------------------------------------------
// search_knowledge view
// -----------------------------------------------------------------------------

describe('searchKnowledgeView', () => {
  const search = call('search_knowledge', { query: 'pricing' })

  test('running, paused, and stopped states', () => {
    expect(searchKnowledgeView(undefined, null).status).toBe('running')
    expect(searchKnowledgeView(undefined, 'interrupted').status).toBe('interrupted')
    const stopped = searchKnowledgeView(undefined, 'cancelled')
    expect(stopped.status).toBe('cancelled')
    expect(stopped.label).toBe('Search stopped')
  })

  test('dedupes sources in first-seen order and counts matches', () => {
    const view = searchKnowledgeView(
      result(search, {
        matches: [
          { source: 'docs/pricing.pdf' },
          { source: 'docs/faq.md' },
          { source: 'docs/pricing.pdf' },
          { nosource: true },
        ],
      }),
      null
    )
    expect(view.sources).toEqual(['docs/pricing.pdf', 'docs/faq.md'])
    expect(view.matchCount).toBe(4)
    expect(view.label).toBe('Searched your knowledge base')
  })

  test('zero matches reads as no matching documents', () => {
    const view = searchKnowledgeView(result(search, { matches: [] }), null)
    expect(view.label).toBe('No matching documents')
    expect(view.sources).toEqual([])
  })

  test('a malformed output degrades to the empty state', () => {
    const view = searchKnowledgeView(result(search, { matches: 'oops' }), null)
    expect(view.sources).toEqual([])
    expect(view.matchCount).toBe(0)
  })

  test('a failed search does not read as "no matching documents"', () => {
    const errored = searchKnowledgeView(
      result(search, { status: 'error', error: 'bad knowledge_base_id' }),
      null
    )
    expect(errored.status).toBe('failed')
    expect(errored.label).toBe('Search failed')

    const crashed = searchKnowledgeView(
      result(search, { error: 'boom', success: false }),
      null
    )
    expect(crashed.status).toBe('failed')
  })
})

describe('sourceDisplayName', () => {
  test('takes the basename of paths and URLs', () => {
    expect(sourceDisplayName('docs/handbook/policies.pdf')).toBe('policies.pdf')
    expect(sourceDisplayName('https://x.test/kb/guide.md')).toBe('guide.md')
    expect(sourceDisplayName('C:\\docs\\guide.pdf')).toBe('guide.pdf')
  })

  test('falls back to the raw string', () => {
    expect(sourceDisplayName('Pricing FAQ')).toBe('Pricing FAQ')
    expect(sourceDisplayName('///')).toBe('///')
  })
})

// -----------------------------------------------------------------------------
// Misc helpers
// -----------------------------------------------------------------------------

describe('helpers', () => {
  test('paramsPreview shows first entry plus overflow count', () => {
    expect(paramsPreview({ owner: 'modulex', repo: 'ui' })).toBe('owner=modulex  +1')
    expect(paramsPreview({})).toBeNull()
    expect(paramsPreview(null)).toBeNull()
  })

  test('lookupItemLabel has copy for every mapped lookup tool', () => {
    expect(lookupItemLabel('get_available_integrations', false)).toBe(
      'Browsing available integrations'
    )
    expect(lookupItemLabel('get_available_integrations', true)).toBe(
      'Browsed available integrations'
    )
    expect(lookupItemLabel('mystery_tool', true)).toBe('Mystery tool')
  })
})
