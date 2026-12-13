// Modified for the self-hosted version of ModuleX.

import { publicApi } from '@/lib/backend'
import { createClientHeaders } from '@/lib/auth/client-utils'

export interface OnboardingProgressPayload {
  version: string | null
  step: string
  segment: string | null
  starter_slug: string | null
  starter_text: string | null
  overture_seen: boolean
}

async function sendOnboardingMutation(
  path: '/onboarding/finish' | '/onboarding/progress',
  method: 'POST' | 'PATCH',
  body: unknown
): Promise<void> {
  const baseUrl = publicApi()
  if (!baseUrl) return

  const headers = await createClientHeaders({ includeOrganization: false })
  const response = await fetch(`${baseUrl}${path}`, {
    method,
    headers,
    body: JSON.stringify(body),
  })

  if (!response.ok) {
    throw new Error(`Onboarding mutation failed with ${response.status}`)
  }
}

export function finishBackendOnboarding(
  outcome: 'completed' | 'skipped',
  version: string | null
): Promise<void> {
  return sendOnboardingMutation('/onboarding/finish', 'POST', {
    outcome,
    version,
  })
}

export function patchBackendOnboardingProgress(
  payload: OnboardingProgressPayload
): Promise<void> {
  return sendOnboardingMutation('/onboarding/progress', 'PATCH', {
    status: 'in_progress',
    ...payload,
  })
}
