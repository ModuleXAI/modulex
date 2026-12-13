import { afterEach, describe, expect, mock, test } from 'bun:test'
import { cleanup, fireEvent, render as rtlRender, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import type { ReactElement } from 'react'
import type { Node as FlowNode } from '@xyflow/react'

/**
 * The display-only mapping's WIRING, which no pure-function test can reach.
 *
 * While AUTHOR_SPLIT_NODE_TYPES is false, a node the user picked as "LLM
 * Router" is stored as `type: "conditional"` + `condition_type: "llm"`, but
 * PRESENTS as an LLM Router and opens the LLM Router inspector. That inspector
 * hardcoded `llm_router_config` when it was written. Pointing it at a legacy
 * node without making it shape-aware would read an empty config and write a
 * SPLIT key onto a node saved as `conditional` — a payload change the backend
 * would 422 on, and one that tsc, the pure tests and the canvas all miss.
 *
 * So these tests assert the exact object handed to `onUpdate`: which key it is
 * written under, and that the legacy `condition_type` discriminator survives.
 * Only the builder catalog is mocked; the inspectors and
 * lib/workflow/routing-node stay real.
 */

mock.module('@/hooks/use-builder-details', () => ({
  useBuilderDetails: () => ({
    builderDetails: null,
    getConditionOperators: () => [
      { value: 'equals', label: 'Equals' },
      { value: 'contains', label: 'Contains' },
    ],
  }),
}))

const { IfElseInspector } = await import('./node-types/if-else-inspector')
const { LLMRouterInspector } = await import('./node-types/llm-router-inspector')
const { LoopInspector } = await import('./node-types/loop-inspector')

afterEach(cleanup)

// LLMConfigSection reaches for the model catalog through React Query.
const render = (ui: ReactElement) => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return rtlRender(<QueryClientProvider client={client}>{ui}</QueryClientProvider>)
}

const routeProps = (node: FlowNode, onUpdate: (u: any) => void) => ({
  node,
  onUpdate,
  disabled: false,
  availableOutputs: [],
  availableNodes: [{ id: 'other', label: 'Other', type: 'llm' }],
  providers: [],
  inactiveProviders: [],
  credentials: {
    getCredentialsForIntegration: () => [],
    hasCredentialForIntegration: () => false,
  },
  onAddCredential: () => {},
})

const node = (data: Record<string, unknown>): FlowNode =>
  ({ id: 'n1', type: String(data.nodeType), position: { x: 0, y: 0 }, data }) as FlowNode

// A routing node as it is authored TODAY: stored as `conditional`, presented
// and inspected as the split type its condition_type names.
describe('a pre-split node keeps its payload shape through the split inspectors', () => {
  test('If/Else writes conditional_config and preserves condition_type', () => {
    const updates: any[] = []
    render(
      <IfElseInspector
        {...routeProps(
          node({
            nodeType: 'conditional',
            conditional_config: {
              condition_type: 'expression',
              expression_branches: [{ id: 'b1', source: 's', operator: 'equals', value: 'v', target: '' }],
              routes: {},
              default_target: null,
            },
          }),
          (u) => updates.push(u)
        )}
      />
    )

    // It read the legacy config: the seeded branch is on screen.
    expect(screen.getAllByLabelText('Condition source')[0]).toHaveProperty('value', 's')

    fireEvent.click(screen.getByRole('button', { name: /add condition/i }))

    expect(updates).toHaveLength(1)
    expect(Object.keys(updates[0])).toEqual(['conditional_config'])
    expect(updates[0].conditional_config.condition_type).toBe('expression')
    expect(updates[0].conditional_config.expression_branches).toHaveLength(2)
    expect(updates[0].if_else_config).toBeUndefined()
  })

  test('LLM Router writes conditional_config and preserves condition_type', () => {
    const updates: any[] = []
    render(
      <LLMRouterInspector
        {...routeProps(
          node({
            nodeType: 'conditional',
            conditional_config: { condition_type: 'llm', routes: { sales: '' }, prompt_template: '' },
          }),
          (u) => updates.push(u)
        )}
      />
    )

    expect(screen.getAllByLabelText('Route name')[0]).toHaveProperty('value', 'sales')

    fireEvent.click(screen.getByRole('button', { name: /add route/i }))

    expect(updates).toHaveLength(1)
    expect(Object.keys(updates[0])).toEqual(['conditional_config'])
    expect(updates[0].conditional_config.condition_type).toBe('llm')
    expect(Object.keys(updates[0].conditional_config.routes).sort()).toEqual(['option_1', 'sales'])
    expect(updates[0].llm_router_config).toBeUndefined()
  })

  test('Loop writes the LoopConfig back one level deeper, under conditional_config', () => {
    const updates: any[] = []
    render(
      <LoopInspector
        {...routeProps(
          node({
            nodeType: 'conditional',
            conditional_config: {
              condition_type: 'loop',
              loop_config: { loop_id: 'items', mode: 'for', max_iterations: 100 },
            },
          }),
          (u) => updates.push(u)
        )}
      />
    )

    // It unwrapped the nested LoopConfig rather than reading a flat one.
    expect(screen.getByLabelText('Loop ID')).toHaveProperty('value', 'items')

    fireEvent.click(screen.getByRole('button', { name: 'FOREACH' }))

    expect(updates).toHaveLength(1)
    expect(Object.keys(updates[0])).toEqual(['conditional_config'])
    expect(updates[0].conditional_config.condition_type).toBe('loop')
    expect(updates[0].conditional_config.loop_config.mode).toBe('foreach')
    expect(updates[0].conditional_config.loop_config.loop_id).toBe('items')
    // The trap the brief called out: never `loop_config.loop_config`.
    expect(updates[0].conditional_config.loop_config.loop_config).toBeUndefined()
    expect(updates[0].loop_config).toBeUndefined()
  })

  test('Loop keeps legacy body fields readable but no longer renders authoring controls for them', () => {
    render(
      <LoopInspector
        {...routeProps(
          node({
            nodeType: 'conditional',
            conditional_config: {
              condition_type: 'loop',
              loop_config: {
                loop_id: 'legacy',
                mode: 'for',
                max_iterations: 100,
                body_target: 'body',
                body_end: 'body',
                exit_target: 'other',
              },
            },
          }),
          () => {}
        )}
      />
    )

    expect(screen.queryByLabelText(/body start node/i)).toBeNull()
    expect(screen.queryByLabelText(/body end node/i)).toBeNull()
    expect(screen.getByLabelText(/exit node/i)).toBeTruthy()
    expect(screen.queryByText(/parallel execution/i)).toBeNull()
  })
})

// The same inspectors, once AUTHOR_SPLIT_NODE_TYPES flips and the backend
// migration has rewritten the nodes.
describe('a post-split node writes its own key', () => {
  test('If/Else writes if_else_config', () => {
    const updates: any[] = []
    render(
      <IfElseInspector
        {...routeProps(
          node({
            nodeType: 'if_else',
            if_else_config: {
              expression_branches: [{ id: 'b1', source: '', operator: 'equals', value: '', target: '' }],
              routes: {},
            },
          }),
          (u) => updates.push(u)
        )}
      />
    )
    fireEvent.click(screen.getByRole('button', { name: /add condition/i }))
    expect(Object.keys(updates[0])).toEqual(['if_else_config'])
    expect(updates[0].if_else_config.condition_type).toBeUndefined()
  })

  test('Loop writes a FLAT loop_config', () => {
    const updates: any[] = []
    render(
      <LoopInspector
        {...routeProps(
          node({ nodeType: 'loop', loop_config: { loop_id: 'items', mode: 'for', max_iterations: 100 } }),
          (u) => updates.push(u)
        )}
      />
    )
    fireEvent.click(screen.getByRole('button', { name: 'FOREACH' }))
    expect(Object.keys(updates[0])).toEqual(['loop_config'])
    expect(updates[0].loop_config.mode).toBe('foreach')
    expect(updates[0].loop_config.loop_config).toBeUndefined()
    expect(updates[0].conditional_config).toBeUndefined()
  })

})
