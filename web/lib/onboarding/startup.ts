export interface InitialOnboardingStateInput {
  shouldShow: boolean
  pathname: string
  reducedMotion: boolean | null
  step?: string | null
  overtureSeen?: boolean | null
}

export interface InitialOnboardingState {
  open: boolean
  showOverture: boolean
}

const OPEN_DELAY_MS = 1200

export interface OnboardingOpenDelayInput {
  startsImmediately: boolean
  reducedMotion: boolean | null
}

export function isSafeOnboardingRoute(pathname: string): boolean {
  return pathname === '/' || pathname.startsWith('/chat/')
}

export function getInitialOnboardingState(
  input: InitialOnboardingStateInput
): InitialOnboardingState {
  const open = input.shouldShow && isSafeOnboardingRoute(input.pathname)
  const isFreshWelcome =
    input.step === null || input.step === undefined || input.step === 'welcome'

  return {
    open,
    showOverture:
      open && !input.reducedMotion && !input.overtureSeen && isFreshWelcome,
  }
}

export function getOnboardingOpenDelay(
  input: OnboardingOpenDelayInput
): number {
  if (input.startsImmediately || input.reducedMotion) return 0
  return OPEN_DELAY_MS
}
