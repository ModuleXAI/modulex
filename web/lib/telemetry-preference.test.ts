import { describe, expect, test } from 'bun:test'

import {
  readTelemetryPreference,
  telemetryPreferenceKey,
  type TelemetryPreferenceStorage,
  writeTelemetryPreference,
} from './telemetry-preference'

class MemoryStorage implements TelemetryPreferenceStorage {
  private values = new Map<string, string>()

  getItem(key: string): string | null {
    return this.values.get(key) ?? null
  }

  setItem(key: string, value: string): void {
    this.values.set(key, value)
  }
}

describe('organization telemetry preference', () => {
  test('uses a versioned key scoped to the organization', () => {
    expect(telemetryPreferenceKey('org_123')).toBe(
      'modulex:telemetry:v1:organization:org_123'
    )
  })

  test('defaults to disabled for missing or malformed values', () => {
    const storage = new MemoryStorage()

    expect(readTelemetryPreference(storage, 'org_123')).toBe(false)
    storage.setItem('modulex:telemetry:v1:organization:org_123', 'enabled')
    expect(readTelemetryPreference(storage, 'org_123')).toBe(false)
  })

  test('stores enabled and disabled selections independently per organization', () => {
    const storage = new MemoryStorage()

    writeTelemetryPreference(storage, 'org_a', true)
    writeTelemetryPreference(storage, 'org_b', false)

    expect(readTelemetryPreference(storage, 'org_a')).toBe(true)
    expect(readTelemetryPreference(storage, 'org_b')).toBe(false)
  })
})
