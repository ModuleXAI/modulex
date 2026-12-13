import { afterEach, beforeEach, describe, expect, mock, test } from 'bun:test'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'

import type { ProjectEndpoint, UpdateEndpointInput } from '@/types/projects'

/**
 * The dialog's WIRING, which no pure-function test can reach.
 *
 * `buildPinnedArgumentsPayload` is unit-tested and correct; what is untested is
 * which array the dialog hands it. Feeding the persisted grants instead of the
 * ticked checkboxes drops every pin on create, and before this file that
 * mutation passed tsc and all 85 tests — including the one named CREATE PATH,
 * because that test restated the composition instead of exercising it.
 *
 * Only DATA SOURCES are mocked here. The dialog, the editor and
 * lib/projects/pinned-arguments stay real: mocking the thing under test is what
 * produced the assertion that passed for the wrong reason.
 */

const ORDERS_CREDENTIAL = {
  credential_id: 'cred-orders',
  integration_name: 'orders',
  display_name: 'Orders EU Key',
}

/** Persisted grants, i.e. what `useEndpointCredentials` reports from the server. */
let persistedGrants: { credential_id: string }[] = []

const PLACEHOLDERS = [
  { token: '{external_subject}', label: 'Identity provider ID', description: 'The sub claim.' },
  { token: '{external_user_id}', label: 'ModuleX user ID', description: 'Our row id.' },
]
const READY_PLACEHOLDERS = { data: PLACEHOLDERS, isError: false, isSuccess: true }
let placeholderQuery: {
  data: typeof PLACEHOLDERS | undefined
  isError: boolean
  isSuccess: boolean
} = READY_PLACEHOLDERS

const updateSpy = mock(async (_args: { endpointId: string; input: UpdateEndpointInput }) => ({}))

mock.module('@/hooks/use-credentials', () => ({
  useCredentials: () => ({
    credentials: { integrations: { orders: { credentials: [ORDERS_CREDENTIAL] } } },
    isLoading: false,
  }),
}))

mock.module('@/hooks/use-knowledge-bases', () => ({
  useKnowledgeBases: () => ({ knowledgeBases: [{ id: 'kb-1', name: 'Handbook' }] }),
}))

mock.module('@/hooks/use-project-bindings', () => ({
  useOrgWorkflows: () => ({ data: { workflows: [] } }),
  useWorkflowDeployments: () => ({ data: { deployments: [] }, isLoading: false }),
}))

/**
 * Spread the real module and override only what this file drives. `mock.module`
 * is process-global, so a mock that enumerates exports strips the ones a sibling
 * test file needs — settings-tab.test.tsx and this one replaced the same module
 * with different subsets and broke each other, visible only in the full suite.
 */
const actualProjectHooks = await import('@/hooks/use-projects')

mock.module('@/hooks/use-projects', () => ({
  ...actualProjectHooks,
  useCreateEndpoint: () => ({ mutateAsync: mock(async () => ({ id: 'new' })) }),
  useUpdateEndpoint: () => ({ mutateAsync: updateSpy }),
  useEndpointCredentials: () => ({ data: persistedGrants }),
  usePinnedArgumentPlaceholders: () => placeholderQuery,
}))

mock.module('@/lib/api/projects', () => ({
  projectsAPI: { grantCredential: mock(async () => ({})), revokeCredential: mock(async () => ({})) },
  isProjectApiError: () => false,
}))

mock.module('sonner', () => ({ toast: { success: () => {}, error: () => {} } }))

const { EndpointDialog } = await import('@/components/projects/endpoint-dialog')

const ENDPOINT: ProjectEndpoint = {
  id: 'endpoint-1',
  project_id: 'project-1',
  name: 'assistant',
  kind: 'assistant',
  path: '/api/v1/assistant',
  workflow_id: null,
  binding_mode: 'live',
  pinned_deployment_id: null,
  sync_status: null,
  assistant_config: {
    system_prompt: 'You are Acme support.',
    knowledge_base_ids: ['kb-1'],
    // A key the dialog does not render — the one #175 was silently wiping.
    max_iterations: 7,
    pinned_arguments: { orders: { user_id: '{external_user_id}' } },
  },
  hitl_policy: null,
  timeout_seconds: 120,
  is_enabled: true,
  created_at: '2026-08-02T00:00:00Z',
  updated_at: '2026-08-02T00:00:00Z',
}

function openDialog() {
  return render(
    <EndpointDialog projectId="project-1" endpoint={ENDPOINT} open onOpenChange={() => {}} />
  )
}

async function saveAndReadConfig() {
  fireEvent.click(screen.getByRole('button', { name: 'Save changes' }))
  await waitFor(() => expect(updateSpy).toHaveBeenCalled())
  return updateSpy.mock.calls[0][0].input.assistant_config
}

beforeEach(() => {
  updateSpy.mockClear()
  persistedGrants = []
  placeholderQuery = READY_PLACEHOLDERS
})

afterEach(cleanup)

describe('EndpointDialog — pinned arguments wiring', () => {
  test('a pin reaches the payload for a credential ticked but NOT yet granted', async () => {
    // The create-path condition, reproduced in edit mode so it is observable:
    // the server reports no grants, the admin has just ticked one. Feeding the
    // persisted grants here yields {} and the pin is silently lost.
    openDialog()

    fireEvent.click(await screen.findByRole('checkbox', { name: 'Orders EU Key' }))

    const config = await saveAndReadConfig()
    expect(config?.pinned_arguments).toEqual({ orders: { user_id: '{external_user_id}' } })
  })

  test('un-ticking the credential drops its pins', async () => {
    // The other half of the same wire. If this passed while the test above
    // failed, the dialog would be reading a constant rather than the checkboxes.
    persistedGrants = [{ credential_id: 'cred-orders' }]
    openDialog()

    const checkbox = await screen.findByRole('checkbox', { name: 'Orders EU Key' })
    // Seeded from the persisted grants by an effect, so wait for it rather than
    // assuming the first paint already has it.
    await waitFor(() => expect(checkbox.getAttribute('aria-checked')).toBe('true'))
    fireEvent.click(checkbox)

    const config = await saveAndReadConfig()
    expect(config?.pinned_arguments).toEqual({})
  })

  test('a stored key the dialog never renders survives the save', async () => {
    // #175's bug, asserted behaviourally rather than by reading the spread.
    persistedGrants = [{ credential_id: 'cred-orders' }]
    openDialog()

    const config = await saveAndReadConfig()
    expect(config?.max_iterations).toBe(7)
    expect(config?.system_prompt).toBe('You are Acme support.')
  })
})

/**
 * The state a user hits when the placeholder API is slow rather than broken.
 * With no served vocabulary the editor has nothing to validate against, so it
 * shows what is stored and refuses edits instead of judging against a guess.
 */
describe('EndpointDialog — placeholder vocabulary unavailable', () => {
  beforeEach(() => {
    persistedGrants = [{ credential_id: 'cred-orders' }]
  })

  test('explains itself and refuses new pins when the list failed', async () => {
    placeholderQuery = { data: undefined, isError: true, isSuccess: false }
    openDialog()

    expect(await screen.findByText(/placeholders could not be loaded/i)).toBeDefined()
    expect(screen.getByRole('button', { name: /add argument/i }).hasAttribute('disabled')).toBe(
      true
    )
  })

  test('says it is loading rather than claiming failure', async () => {
    placeholderQuery = { data: undefined, isError: false, isSuccess: false }
    openDialog()

    expect(await screen.findByText(/loading the available placeholders/i)).toBeDefined()
  })

  test('KEEPS the existing pins exactly as stored through a save', async () => {
    // The refusal must cost the admin nothing: editing the system prompt while
    // the list is down cannot be allowed to blank out a live scope.
    placeholderQuery = { data: undefined, isError: true, isSuccess: false }
    openDialog()

    expect(await screen.findByDisplayValue('user_id')).toBeDefined()

    const config = await saveAndReadConfig()
    expect(config?.pinned_arguments).toEqual({ orders: { user_id: '{external_user_id}' } })
  })
})
