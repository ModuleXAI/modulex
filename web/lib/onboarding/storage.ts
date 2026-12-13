/**
 * Per-user onboarding record — the single source of "has this user seen the
 * first-run experience". Keyed by Clerk user id so a shared device never
 * leaks completion state across accounts. Pure over a storage seam
 * (localStorage-compatible) so transitions are unit-testable in bun:test.
 */

export type OnboardingStatus = 'pending' | 'done'
export type OnboardingOutcome = 'completed' | 'skipped'

export interface OnboardingRecord {
  version: 1
  status: OnboardingStatus
  /** 0-based resume index into ONBOARDING_STEPS. */
  step: number
  segment: string | null
  starterSlug: string | null
  /** Prompt text planted into the composer at handoff. */
  starterText: string | null
  /** The cinematic overture plays exactly once — set after the first showing. */
  overtureSeen?: boolean
  outcome?: OnboardingOutcome
}

export interface RecordStore {
  getItem(key: string): string | null
  setItem(key: string, value: string): void
}

export const onboardingKey = (userId: string) =>
  `modulex_onboarding:v1:${userId}`

export function readOnboardingRecord(
  store: RecordStore,
  userId: string
): OnboardingRecord | null {
  const raw = store.getItem(onboardingKey(userId))
  if (!raw) return null
  try {
    const parsed = JSON.parse(raw) as OnboardingRecord
    if (parsed?.version !== 1) return null
    return parsed
  } catch {
    return null
  }
}

export function writeOnboardingRecord(
  store: RecordStore,
  userId: string,
  record: OnboardingRecord
): void {
  store.setItem(onboardingKey(userId), JSON.stringify(record))
}

/**
 * Arms the pending record for a brand-new user. No-op when any record exists
 * (pending = resume it; done = never show again). Returns the record now in
 * effect.
 */
export function armOnboarding(
  store: RecordStore,
  userId: string
): OnboardingRecord | null {
  const existing = readOnboardingRecord(store, userId)
  if (existing) return existing
  const fresh: OnboardingRecord = {
    version: 1,
    status: 'pending',
    step: 0,
    segment: null,
    starterSlug: null,
    starterText: null,
  }
  writeOnboardingRecord(store, userId, fresh)
  return fresh
}

/**
 * Terminal transition. Idempotent: an already-done record keeps its original
 * outcome (a completed run can never be downgraded to skipped). Writing a
 * done record even when none exists covers the skip-before-arm edge.
 */
export function finishOnboarding(
  store: RecordStore,
  userId: string,
  outcome: OnboardingOutcome
): void {
  const existing = readOnboardingRecord(store, userId)
  if (existing?.status === 'done') return
  writeOnboardingRecord(store, userId, {
    version: 1,
    status: 'done',
    step: existing?.step ?? 0,
    segment: existing?.segment ?? null,
    starterSlug: existing?.starterSlug ?? null,
    starterText: existing?.starterText ?? null,
    outcome,
  })
}
