// Modified for the self-hosted version of ModuleX.
import 'server-only'

import { getBootstrap } from './get-current-user'
import { cookies } from 'next/headers'
import { cache } from 'react'
import {
  DEFAULT_BACKEND_ONBOARDING_STATE,
  parseBackendOnboardingState,
  type BackendOnboardingState,
} from '@/lib/onboarding/backend'

export interface ServerOrganizationResult {
  orgId: string | null
  wasCreated: boolean
  onboarding: BackendOnboardingState
  // True when org identity came from the session cookie and onboarding was
  // NOT resolved (fast path). The layout then streams onboarding via
  // getDeferredOnboardingState() behind Suspense instead of blocking HTML.
  onboardingDeferred: boolean
}

export const getOrEnsureOrganization = cache(async (): Promise<ServerOrganizationResult> => {
  const session = await getBootstrap()
  const selected = (await cookies()).get('selected_organization_id')?.value
  const orgs = session?.organizations ?? []
  return {
    orgId: orgs.find(org => org.id === selected)?.id ?? orgs[0]?.id ?? null,
    wasCreated: false,
    onboarding: session ? parseBackendOnboardingState(session.onboarding) : DEFAULT_BACKEND_ONBOARDING_STATE,
    onboardingDeferred: false,
  }
})

export const getDeferredOnboardingState = cache(async () => (await getOrEnsureOrganization()).onboarding)
