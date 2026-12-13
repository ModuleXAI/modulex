import { describe, expect, test } from 'bun:test'
import {
  getInitialOnboardingState,
  getOnboardingOpenDelay,
} from './startup'

describe('getInitialOnboardingState', () => {
  test('starts backend-eligible users on the welcome overture before the app is exposed', () => {
    expect(
      getInitialOnboardingState({
        shouldShow: true,
        pathname: '/',
        reducedMotion: false,
      })
    ).toEqual({ open: true, showOverture: true })
  })

  test('does not auto-open when backend says the user is not eligible', () => {
    expect(
      getInitialOnboardingState({
        shouldShow: false,
        pathname: '/chat/thread_123',
        reducedMotion: false,
      })
    ).toEqual({ open: false, showOverture: false })
  })

  test('does not auto-open on unsafe routes', () => {
    expect(
      getInitialOnboardingState({
        shouldShow: true,
        pathname: '/settings/billing',
        reducedMotion: false,
      })
    ).toEqual({ open: false, showOverture: false })
  })

  test('opens immediately without the overture under reduced motion', () => {
    expect(
      getInitialOnboardingState({
        shouldShow: true,
        pathname: '/',
        reducedMotion: true,
      })
    ).toEqual({ open: true, showOverture: false })
  })

  test('does not replay the overture for resumed onboarding', () => {
    expect(
      getInitialOnboardingState({
        shouldShow: true,
        pathname: '/',
        reducedMotion: false,
        step: 'starter',
        overtureSeen: true,
      })
    ).toEqual({ open: true, showOverture: false })
  })

  test('does not delay an immediate first-run opening', () => {
    expect(
      getOnboardingOpenDelay({
        startsImmediately: true,
        reducedMotion: false,
      })
    ).toBe(0)
  })

  test('keeps the existing resume delay for non-immediate openings', () => {
    expect(
      getOnboardingOpenDelay({
        startsImmediately: false,
        reducedMotion: false,
      })
    ).toBe(1200)
  })
})
