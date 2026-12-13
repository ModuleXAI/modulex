/**
 * Rate-limit gate.
 *
 * A 429 `rate_limit_exceeded` denial carries a Retry-After window. This tiny
 * global store records when the window elapses so every run-start surface
 * (composer, assistant, workflow builder) can BLOCK resubmit until then: the
 * send/run actions check `remainingSeconds()` and refuse while blocked.
 *
 * The window only ever extends, never shortens: a second 429 with a longer
 * Retry-After pushes the deadline out, but a shorter one does not pull it in.
 */
import { create } from 'zustand'

interface RateLimitState {
  /** Epoch milliseconds at which the block elapses, or null when not blocked. */
  blockedUntil: number | null
  block: (seconds: number) => void
  clear: () => void
  /** Whole seconds remaining (0 when not blocked). Pure read — no ticking. */
  remainingSeconds: () => number
  isBlocked: () => boolean
}

export const useRateLimitStore = create<RateLimitState>((set, get) => ({
  blockedUntil: null,
  block: (seconds) => {
    const until = Date.now() + Math.max(0, seconds) * 1000
    const current = get().blockedUntil
    set({ blockedUntil: current && current > until ? current : until })
  },
  clear: () => set({ blockedUntil: null }),
  remainingSeconds: () => {
    const until = get().blockedUntil
    if (!until) return 0
    const remaining = Math.ceil((until - Date.now()) / 1000)
    return remaining > 0 ? remaining : 0
  },
  isBlocked: () => get().remainingSeconds() > 0,
}))
