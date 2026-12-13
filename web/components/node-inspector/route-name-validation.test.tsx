import { afterEach, describe, expect, mock, test } from 'bun:test'
import { cleanup, fireEvent, render as rtlRender, screen } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { useState } from 'react'
import type { ReactElement } from 'react'
import type { Node as FlowNode } from '@xyflow/react'

/**
 * Route keys are JSON Pointer path segments in the patches the collaborative
 * layer emits, so `/` and `~` are rejected by the backend. A rejected save here
 * is not a tidy 422: the invalid key sits in the room's in-memory schema and
 * broadcasts to peers while every batch containing it is refused by the
 * database, so the user watches work on screen that is already lost. These
 * tests assert the value never reaches the config in the first place.
 *
 * Both inspectors are covered. The LEGACY one is the one live users are on:
 * while AUTHOR_SPLIT_NODE_TYPES is false, every routing node created is a
 * `conditional`.
 */

mock.module('@/hooks/use-builder-details', () => ({
  useBuilderDetails: () => ({
    builderDetails: null,
    getConditionOperators: () => [{ value: 'equals', label: 'Equals' }],
  }),
}))

const { LLMRouterInspector } = await import('./node-types/llm-router-inspector')
const { ConditionalInspector } = await import('./node-types/conditional-inspector')

afterEach(cleanup)

const render = (ui: ReactElement) => {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return rtlRender(<QueryClientProvider client={client}>{ui}</QueryClientProvider>)
}

/** Feeds onUpdate back into the node, so the field behaves as it does on the canvas. */
function Harness({
  which,
  initial,
}: {
  which: 'split' | 'legacy'
  initial: Record<string, string>
}) {
  const legacy = which === 'legacy'
  const [config, setConfig] = useState<Record<string, any>>(
    legacy
      ? { condition_type: 'llm', routes: initial, prompt_template: '' }
      : { routes: initial, prompt_template: '' }
  )
  const key = legacy ? 'conditional_config' : 'llm_router_config'
  const node = {
    id: 'n1',
    type: legacy ? 'conditional' : 'llm_router',
    position: { x: 0, y: 0 },
    data: { nodeType: legacy ? 'conditional' : 'llm_router', [key]: config },
  } as FlowNode
  const Inspector = legacy ? ConditionalInspector : LLMRouterInspector
  return (
    <>
      <Inspector
        node={node}
        onUpdate={(u: any) => setConfig((c) => ({ ...c, ...u[key] }))}
        disabled={false}
        availableOutputs={[]}
        availableNodes={[{ id: 'other', label: 'Other', type: 'llm' }]}
        providers={[]}
        inactiveProviders={[]}
        credentials={{ getCredentialsForIntegration: () => [], hasCredentialForIntegration: () => false }}
        onAddCredential={() => {}}
      />
      {/* The committed document, so a test can assert what would be saved. */}
      <output data-testid="committed">{JSON.stringify(config.routes)}</output>
    </>
  )
}

const committed = () => JSON.parse(screen.getByTestId('committed').textContent || '{}')
const nameInputs = () => screen.getAllByLabelText('Route name') as HTMLInputElement[]

for (const which of ['split', 'legacy'] as const) {
  describe(`${which} inspector — route key charset`, () => {
    test('a / is shown in the field but never reaches the config', () => {
      render(<Harness which={which} initial={{ sales: 'other' }} />)
      fireEvent.change(nameInputs()[0], { target: { value: 'yes/no' } })

      // Input preserved on error, per the design system's validation rule…
      expect(nameInputs()[0].value).toBe('yes/no')
      expect(screen.getByRole('alert').textContent).toBe("Route names can't contain / or ~.")
      expect(nameInputs()[0].getAttribute('aria-invalid')).toBe('true')
      // …and the document is untouched, per the backend constraint.
      expect(committed()).toEqual({ sales: 'other' })
    })

    test('a ~ is rejected the same way', () => {
      render(<Harness which={which} initial={{ sales: 'other' }} />)
      fireEvent.change(nameInputs()[0], { target: { value: 'a~b' } })
      expect(screen.getByRole('alert').textContent).toBe("Route names can't contain / or ~.")
      expect(committed()).toEqual({ sales: 'other' })
    })

    test('everything else is still accepted — spaces, non-ASCII, punctuation, case', () => {
      for (const name of ['Needs Review', 'üç', "it's, urgent!", 'MixedCase']) {
        cleanup()
        render(<Harness which={which} initial={{ sales: 'other' }} />)
        fireEvent.change(nameInputs()[0], { target: { value: name } })
        expect(screen.queryByRole('alert')).toBeNull()
        expect(committed()).toEqual({ [name]: 'other' })
      }
    })

    test('a stored invalid name reads as invalid and can be edited back to legal', () => {
      render(<Harness which={which} initial={{ 'yes/no': 'other' }} />)
      // Shown as invalid rather than silently accepted.
      expect(screen.getByRole('alert').textContent).toBe("Route names can't contain / or ~.")
      expect(committed()).toEqual({ 'yes/no': 'other' })

      // And repairable: removing the slash commits.
      fireEvent.change(nameInputs()[0], { target: { value: 'yesno' } })
      expect(screen.queryByRole('alert')).toBeNull()
      expect(committed()).toEqual({ yesno: 'other' })
    })

    // Continuous typing is only safe because these two commits are also gated:
    // typing toward "supportx" passes through "support", and clearing a field
    // to retype passes through "". Both would silently destroy a route.
    test('renaming onto an existing route name is refused, not silently merged', () => {
      render(<Harness which={which} initial={{ sales: 'other', support: 'other' }} />)
      fireEvent.change(nameInputs()[0], { target: { value: 'support' } })
      expect(screen.getByRole('alert').textContent).toBe('That route name is already used.')
      expect(Object.keys(committed())).toEqual(['sales', 'support'])
    })

    test('an empty name is refused', () => {
      render(<Harness which={which} initial={{ sales: 'other' }} />)
      fireEvent.change(nameInputs()[0], { target: { value: '' } })
      expect(screen.getByRole('alert').textContent).toBe("Route name can't be empty.")
      expect(committed()).toEqual({ sales: 'other' })
    })

    test('a rename keeps its row in place instead of jumping to the end', () => {
      render(<Harness which={which} initial={{ sales: 'other', support: 'other' }} />)
      fireEvent.change(nameInputs()[0], { target: { value: 'salesx' } })
      expect(nameInputs().map((i) => i.value)).toEqual(['salesx', 'support'])
      expect(Object.keys(committed())).toEqual(['salesx', 'support'])
    })

    test('focus survives a committed keystroke, so a name can be typed continuously', () => {
      render(<Harness which={which} initial={{ sales: 'other' }} />)
      const input = nameInputs()[0]
      input.focus()
      fireEvent.change(input, { target: { value: 'salesx' } })
      expect(document.activeElement).toBe(nameInputs()[0])
    })
  })
}

describe('addRoute is unaffected', () => {
  test('generated option_N names are minted and committed as before', () => {
    render(<Harness which="split" initial={{ sales: 'other' }} />)
    fireEvent.click(screen.getByRole('button', { name: /add route/i }))
    expect(Object.keys(committed()).sort()).toEqual(['option_1', 'sales'])
    expect(screen.queryByRole('alert')).toBeNull()
  })
})
