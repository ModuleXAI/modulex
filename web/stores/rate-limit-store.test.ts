import { afterEach, describe, expect, test } from 'bun:test'

import { useRateLimitStore } from './rate-limit-store'

afterEach(() => {
  useRateLimitStore.getState().clear()
})

describe('rate-limit gate', () => {
  test('starts unblocked', () => {
    const s = useRateLimitStore.getState()
    expect(s.isBlocked()).toBe(false)
    expect(s.remainingSeconds()).toBe(0)
  })

  test('block sets a remaining window', () => {
    useRateLimitStore.getState().block(30)
    const remaining = useRateLimitStore.getState().remainingSeconds()
    expect(remaining).toBeGreaterThan(25)
    expect(remaining).toBeLessThanOrEqual(30)
    expect(useRateLimitStore.getState().isBlocked()).toBe(true)
  })

  test('block only extends, never shortens, the window', () => {
    useRateLimitStore.getState().block(60)
    useRateLimitStore.getState().block(5) // shorter — must not pull the deadline in
    expect(useRateLimitStore.getState().remainingSeconds()).toBeGreaterThan(50)
  })

  test('clear resets the window', () => {
    useRateLimitStore.getState().block(60)
    useRateLimitStore.getState().clear()
    expect(useRateLimitStore.getState().isBlocked()).toBe(false)
    expect(useRateLimitStore.getState().remainingSeconds()).toBe(0)
  })

  test('block(0) does not block', () => {
    useRateLimitStore.getState().block(0)
    expect(useRateLimitStore.getState().remainingSeconds()).toBe(0)
  })
})
