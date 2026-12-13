export type BackendOnboardingStatus =
  | 'not_started'
  | 'in_progress'
  | 'completed'
  | 'skipped'

export interface BackendOnboardingState {
  shouldShow: boolean
  status: BackendOnboardingStatus | null
  version: string | null
  step: string | null
  segment: string | null
  starterSlug: string | null
  starterText: string | null
  overtureSeen: boolean
}

export const DEFAULT_BACKEND_ONBOARDING_STATE: BackendOnboardingState = {
  shouldShow: false,
  status: null,
  version: null,
  step: null,
  segment: null,
  starterSlug: null,
  starterText: null,
  overtureSeen: false,
}

const ONBOARDING_STATUSES: readonly BackendOnboardingStatus[] = [
  'not_started',
  'in_progress',
  'completed',
  'skipped',
] as const

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}

function stringOrNull(value: unknown): string | null {
  return typeof value === 'string' ? value : null
}

function parseStatus(value: unknown): BackendOnboardingStatus | null {
  return typeof value === 'string' &&
    ONBOARDING_STATUSES.includes(value as BackendOnboardingStatus)
    ? (value as BackendOnboardingStatus)
    : null
}

export function parseBackendOnboardingState(
  value: unknown
): BackendOnboardingState {
  if (!isObject(value)) return DEFAULT_BACKEND_ONBOARDING_STATE

  const status = parseStatus(value.status)
  if (!status) return DEFAULT_BACKEND_ONBOARDING_STATE

  const shouldShow =
    value.should_show === true &&
    (status === 'not_started' || status === 'in_progress')

  return {
    shouldShow,
    status,
    version: stringOrNull(value.version),
    step: stringOrNull(value.step),
    segment: stringOrNull(value.segment),
    starterSlug: stringOrNull(value.starter_slug),
    starterText: stringOrNull(value.starter_text),
    overtureSeen: value.overture_seen === true,
  }
}
