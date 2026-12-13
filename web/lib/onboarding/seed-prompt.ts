/**
 * One-shot handoff: "onboarding just closed — plant this prompt in the live
 * composer." sessionStorage (not a query param) so it survives the overlay
 * unmount without polluting the URL, cleared after a single read; the event
 * ping lets an already-mounted assistant surface consume it immediately
 * without waiting for a remount. Mirrors lib/composer/start-fresh.ts.
 */
const KEY = 'onboarding:seed-prompt'

export const ONBOARDING_SEED_EVENT = 'onboarding:seed-prompt'

export function markOnboardingSeedPrompt(text: string): void {
  if (typeof window === 'undefined' || !text) return
  sessionStorage.setItem(KEY, text)
  window.dispatchEvent(new CustomEvent(ONBOARDING_SEED_EVENT))
}

export function consumeOnboardingSeedPrompt(): string | null {
  if (typeof window === 'undefined') return null
  const text = sessionStorage.getItem(KEY)
  if (text) sessionStorage.removeItem(KEY)
  return text
}
