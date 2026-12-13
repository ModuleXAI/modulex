import { describe, expect, test } from 'bun:test'
import {
  armOnboarding,
  finishOnboarding,
  onboardingKey,
  readOnboardingRecord,
  writeOnboardingRecord,
  type OnboardingRecord,
  type RecordStore,
} from './storage'

function makeStore(): RecordStore {
  const map = new Map<string, string>()
  return {
    getItem: (key) => map.get(key) ?? null,
    setItem: (key, value) => {
      map.set(key, value)
    },
  }
}

const USER = 'user_abc'

describe('onboardingKey', () => {
  test('is versioned and per-user', () => {
    expect(onboardingKey(USER)).toBe('modulex_onboarding:v1:user_abc')
  })
})

describe('readOnboardingRecord', () => {
  test('returns null when nothing stored', () => {
    expect(readOnboardingRecord(makeStore(), USER)).toBeNull()
  })

  test('returns null on malformed JSON instead of throwing', () => {
    const store = makeStore()
    store.setItem(onboardingKey(USER), '{not json')
    expect(readOnboardingRecord(store, USER)).toBeNull()
  })

  test('returns null on unknown version', () => {
    const store = makeStore()
    store.setItem(
      onboardingKey(USER),
      JSON.stringify({ version: 99, status: 'pending', step: 0 })
    )
    expect(readOnboardingRecord(store, USER)).toBeNull()
  })
})

describe('write/read round-trip', () => {
  test('preserves every field', () => {
    const store = makeStore()
    const record: OnboardingRecord = {
      version: 1,
      status: 'pending',
      step: 2,
      segment: 'dev',
      starterSlug: 'github',
      starterText: 'Open a GitHub issue from this bug report',
    }
    writeOnboardingRecord(store, USER, record)
    expect(readOnboardingRecord(store, USER)).toEqual(record)
  })
})

describe('armOnboarding', () => {
  test('creates a fresh pending record when none exists', () => {
    const store = makeStore()
    const record = armOnboarding(store, USER)
    expect(record).toEqual({
      version: 1,
      status: 'pending',
      step: 0,
      segment: null,
      starterSlug: null,
      starterText: null,
    })
    expect(readOnboardingRecord(store, USER)).toEqual(record)
  })

  test('does not overwrite an existing pending record', () => {
    const store = makeStore()
    const existing: OnboardingRecord = {
      version: 1,
      status: 'pending',
      step: 2,
      segment: 'research',
      starterSlug: null,
      starterText: null,
    }
    writeOnboardingRecord(store, USER, existing)
    expect(armOnboarding(store, USER)).toEqual(existing)
  })

  test('does not resurrect a done record', () => {
    const store = makeStore()
    finishOnboarding(store, USER, 'skipped')
    const record = armOnboarding(store, USER)
    expect(record?.status).toBe('done')
    expect(record?.outcome).toBe('skipped')
  })
})

describe('finishOnboarding', () => {
  test('marks done with outcome, preserving segment/starter', () => {
    const store = makeStore()
    writeOnboardingRecord(store, USER, {
      version: 1,
      status: 'pending',
      step: 3,
      segment: 'personal',
      starterSlug: 'google_tasks',
      starterText: 'Add a task to follow up with the vendor by Friday',
    })
    finishOnboarding(store, USER, 'completed')
    const record = readOnboardingRecord(store, USER)
    expect(record?.status).toBe('done')
    expect(record?.outcome).toBe('completed')
    expect(record?.segment).toBe('personal')
    expect(record?.starterText).toBe(
      'Add a task to follow up with the vendor by Friday'
    )
  })

  test('writes a done record even when none exists (skip-before-arm edge)', () => {
    const store = makeStore()
    finishOnboarding(store, USER, 'skipped')
    const record = readOnboardingRecord(store, USER)
    expect(record?.status).toBe('done')
    expect(record?.outcome).toBe('skipped')
  })

  test('never downgrades a completed record to skipped', () => {
    const store = makeStore()
    finishOnboarding(store, USER, 'completed')
    finishOnboarding(store, USER, 'skipped')
    expect(readOnboardingRecord(store, USER)?.outcome).toBe('completed')
  })
})

describe('per-user isolation', () => {
  test('one user record is invisible to another', () => {
    const store = makeStore()
    armOnboarding(store, USER)
    expect(readOnboardingRecord(store, 'user_other')).toBeNull()
  })
})
