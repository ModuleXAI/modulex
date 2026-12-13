import { getDeferredOnboardingState } from '@/lib/auth/server-organization'
import { OnboardingExperience } from './onboarding-experience'

// Fast-path onboarding: the org cookie let the layout skip the backend
// bootstrap fetch, so onboarding state arrives here instead — awaited behind
// the layout's Suspense boundary, streaming in after the shell. Renders the
// exact tree the slow path renders, just later.
export async function DeferredOnboarding() {
  const onboarding = await getDeferredOnboardingState()
  return <OnboardingExperience onboarding={onboarding} />
}
