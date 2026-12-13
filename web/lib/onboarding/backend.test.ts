import { describe, expect, test } from 'bun:test'
import { parseBackendOnboardingState } from './backend'

describe('parseBackendOnboardingState', () => {
  test('normalizes the backend snake_case onboarding object', () => {
    expect(
      parseBackendOnboardingState({
        should_show: true,
        status: 'in_progress',
        version: '2026-07-first-run',
        step: 'starter',
        segment: 'dev',
        starter_slug: 'github',
        starter_text: 'Create a GitHub issue from this bug report',
        overture_seen: true,
      })
    ).toEqual({
      shouldShow: true,
      status: 'in_progress',
      version: '2026-07-first-run',
      step: 'starter',
      segment: 'dev',
      starterSlug: 'github',
      starterText: 'Create a GitHub issue from this bug report',
      overtureSeen: true,
    })
  })

  test('defaults missing or malformed onboarding to not shown', () => {
    expect(parseBackendOnboardingState(null).shouldShow).toBe(false)
    expect(parseBackendOnboardingState({ should_show: true, status: 'done' })).toEqual({
      shouldShow: false,
      status: null,
      version: null,
      step: null,
      segment: null,
      starterSlug: null,
      starterText: null,
      overtureSeen: false,
    })
  })
})
