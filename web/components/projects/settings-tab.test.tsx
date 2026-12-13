// Modified for ModuleX Community.
import { afterEach, beforeEach, describe, expect, mock, test } from 'bun:test'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'

import type { CustomDomainCheck, ProjectDetail, UpdateProjectInput } from '@/types/projects'

/**
 * The Verify button, which shipped sending only `PATCH /api/projects/{id}` and
 * never calling the verification endpoint — so a project could never leave
 * `pending` from the UI, and nothing looked broken because the missing proxy
 * route answered with the application's HTML shell.
 *
 * Only data sources are mocked; the tab, the result block and the copy are real.
 */

const CHECK_OK: CustomDomainCheck = {
  domain: 'api.acme.com',
  is_apex: false,
  ok: true,
  custom_domain_status: 'verifying',
  matched_via: 'CNAME',
  records: [
    { record_type: 'CNAME', name: 'api', expected: 't.example', found: ['t.example'], ok: true, detail: null },
    { record_type: 'TXT', name: 'asuid.api', expected: 'ABC', found: ['abc'], ok: true, detail: null },
  ],
}

const PROXIED_DETAIL =
  'This name answers with A records that are not this environment&apos;s ingress. If your DNS provider is proxying it — Cloudflare&apos;s orange cloud, for example — turn that off: the CNAME has to be visible to the certificate authority.'

const CHECK_FAILING: CustomDomainCheck = {
  domain: 'api.acme.com',
  is_apex: false,
  ok: false,
  custom_domain_status: 'pending',
  matched_via: null,
  records: [
    {
      record_type: 'CNAME',
      name: 'api',
      expected: 't.example',
      found: ['1.2.3.4'],
      ok: false,
      detail: PROXIED_DETAIL,
    },
    {
      record_type: 'TXT',
      name: 'asuid.api',
      expected: 'ABC',
      found: [],
      ok: false,
      detail: 'No ownership TXT record found yet.',
    },
  ],
}

let checkResult: CustomDomainCheck = CHECK_OK
const patchSpy = mock(async (_input: UpdateProjectInput) => ({}))
const verifySpy = mock(async () => checkResult)

/**
 * Spread the real module and override only what this file drives.
 *
 * `mock.module` is process-global and REPLACES the module for every test file
 * in the run, so a mock that enumerates exports silently strips the ones a
 * sibling needs — this file listing three hooks broke endpoint-dialog.test.tsx
 * on `useEndpointSchemaPreview`, and only in the full suite. Deriving the shape
 * instead of restating it makes the mock additive and order-independent.
 */
const actualProjectHooks = await import('@/hooks/use-projects')

mock.module('@/hooks/use-projects', () => ({
  ...actualProjectHooks,
  useUpdateProject: () => ({ mutateAsync: patchSpy, isPending: false }),
  useVerifyCustomDomain: () => ({ mutateAsync: verifySpy, isPending: false }),
  useDeleteProject: () => ({ mutateAsync: mock(async () => ({})), isPending: false }),
}))

mock.module('sonner', () => ({ toast: Object.assign(() => {}, { success: () => {}, error: () => {} }) }))

mock.module('@/lib/api/projects', () => ({ isProjectApiError: () => false }))

mock.module('next/navigation', () => ({ useRouter: () => ({ push: () => {}, refresh: () => {} }) }))

const { SettingsTab } = await import('@/components/projects/settings-tab')

function makeProject(overrides: Partial<ProjectDetail> = {}): ProjectDetail {
  return {
    id: 'project-1',
    organization_id: 'org-1',
    slug: 'acme',
    name: 'Acme',
    description: null,
    logo_file_id: null,
    subdomain_label: 'acme1234',
    base_url: 'https://acme1234.projects-staging.modulex.example',
    custom_domain: 'api.acme.com',
    custom_domain_status: 'pending',
    custom_domain_verification: {
      cname_target: 't.example',
      txt_name: 'asuid.api',
      txt_value: 'ABC',
    },
    custom_domains_supported: true,
    verifier_provider: 'clerk',
    auth_epoch: 1,
    version: 1,
    endpoint_count: 0,
    settings: null,
    created_at: '2026-08-02T00:00:00Z',
    updated_at: '2026-08-02T00:00:00Z',
    ...overrides,
  }
}

const pressVerify = () => fireEvent.click(screen.getByRole('button', { name: 'Verify' }))

beforeEach(() => {
  patchSpy.mockClear()
  verifySpy.mockClear()
  checkResult = CHECK_OK
})

afterEach(cleanup)

describe('SettingsTab — custom domain verification', () => {
  test('CALLS the verification endpoint, not just PATCH', async () => {
    // The blocking bug: pressing Verify fired one PATCH and stopped, so the
    // project sat at `pending` forever with nothing looking wrong.
    render(<SettingsTab project={makeProject()} />)
    pressVerify()

    await waitFor(() => expect(verifySpy).toHaveBeenCalledTimes(1))
  })

  test('does not re-save a domain that has not changed', async () => {
    render(<SettingsTab project={makeProject()} />)
    pressVerify()

    await waitFor(() => expect(verifySpy).toHaveBeenCalled())
    expect(patchSpy).not.toHaveBeenCalled()
  })

  test('saves first, then verifies, when the domain was edited', async () => {
    render(<SettingsTab project={makeProject()} />)

    fireEvent.change(screen.getByLabelText(/domain/i), { target: { value: 'new.acme.com' } })
    pressVerify()

    await waitFor(() => expect(verifySpy).toHaveBeenCalled())
    expect(patchSpy).toHaveBeenCalledWith({ custom_domain: 'new.acme.com' })
    // Order matters: verifying before the new name is stored would check the old one.
    expect(patchSpy.mock.invocationCallOrder[0]).toBeLessThan(verifySpy.mock.invocationCallOrder[0])
  })

  test("renders each failing record's detail, which is the whole point", async () => {
    checkResult = CHECK_FAILING
    render(<SettingsTab project={makeProject()} />)
    pressVerify()

    // The proxied-DNS sentence, verbatim — a generic message cannot help here.
    expect(await screen.findByText(/Cloudflare/)).toBeDefined()
    expect(await screen.findByText(/No ownership TXT record found yet/)).toBeDefined()
  })

  test('a check that does not pass never reads as a failure', async () => {
    checkResult = CHECK_FAILING
    render(<SettingsTab project={makeProject()} />)
    pressVerify()

    await waitFor(() => expect(verifySpy).toHaveBeenCalled())
    // `ok: false` leaves the project where it was; wording that sounds final
    // would tell the admin to stop pressing a button they should keep pressing.
    expect(screen.queryByText(/failed/i)).toBeNull()
    expect(await screen.findByText(/press Verify again/i)).toBeDefined()
  })

  test('shows the reconciler reason on a failed binding', async () => {
    // Written by psql inside .github/workflows/projects-custom-domains.yml, so
    // it exists in no Python source — the branch looked dead until the workflow
    // turned up. It is what a real binding failure reports.
    const reason = 'Certificate issuance timed out after 30 minutes.'
    render(
      <SettingsTab
        project={makeProject({
          custom_domain_status: 'failed',
          settings: { custom_domain_error: reason },
        })}
      />
    )

    expect(await screen.findByText(reason)).toBeDefined()
  })

  test('a failed binding with no stated reason still says something usable', async () => {
    // The workflow clears the key on success, so `failed` without one is
    // reachable. The fallback has to stand on its own rather than trail off.
    render(<SettingsTab project={makeProject({ custom_domain_status: 'failed' })} />)

    expect(await screen.findByText(/could not finish setting up this domain/i)).toBeDefined()
  })

  test('explains what `verifying` is waiting for', async () => {
    // Without this the badge reads as a hung spinner and the admin goes looking
    // for a step that does not exist.
    render(<SettingsTab project={makeProject({ custom_domain_status: 'verifying' })} />)

    const note = await screen.findByText(/certificate is being issued/i)
    expect(note.textContent).toMatch(/5 to 20 minutes/)
    expect(note.textContent).toMatch(/nothing further from you/i)
  })

  test('removes a domain with clear_custom_domain, never a null', async () => {
    // The service distinguishes "absent" from "explicitly cleared":
    // `custom_domain: null` returns 200 and changes nothing, so a Remove button
    // sending it would look like it worked and leave the domain in place.
    render(<SettingsTab project={makeProject()} />)

    fireEvent.click(screen.getByRole('button', { name: 'Remove' }))

    await waitFor(() => expect(patchSpy).toHaveBeenCalled())
    expect(patchSpy).toHaveBeenCalledWith({ clear_custom_domain: true })
    expect(patchSpy.mock.calls[0][0]).not.toHaveProperty('custom_domain')
  })

  test('offers CNAME and TXT only — an A record can never be issued a certificate', async () => {
    render(<SettingsTab project={makeProject()} />)

    expect(await screen.findByText('CNAME')).toBeDefined()
    expect(screen.getByText('TXT')).toBeDefined()
    expect(screen.queryByText(/^A$/)).toBeNull()
  })
})
