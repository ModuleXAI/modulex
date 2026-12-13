import { describe, expect, test } from 'bun:test'

import {
  BUILTIN_TOOL_NAMES,
  toOptionalExpiryIso,
  validateExternalToolName,
  validateKeyName,
  validateRateLimit,
  validateServerBasics,
} from './validation'

describe('MCP publishing validation', () => {
  test('enforces server text limits in UTF-8 bytes', () => {
    expect(validateServerBasics('  Production  ', '  Description  ')).toEqual({
      name: 'Production',
      description: 'Description',
      errors: {},
    })
    expect(validateServerBasics('😀'.repeat(65), '')).toMatchObject({
      errors: { name: 'Server name must be 256 bytes or fewer.' },
    })
    expect(validateServerBasics('Valid', '界'.repeat(1366))).toMatchObject({
      errors: { description: 'Description must be 4096 bytes or fewer.' },
    })
  })

  test('validates key names and request rates against backend limits', () => {
    expect(validateKeyName('  Deployment key  ')).toEqual({ value: 'Deployment key' })
    expect(validateKeyName('')).toEqual({ error: 'Key name is required.' })
    expect(validateKeyName('界'.repeat(43))).toEqual({
      error: 'Key name must be 128 bytes or fewer.',
    })
    expect(validateRateLimit(1)).toBeNull()
    expect(validateRateLimit(1000)).toBeNull()
    expect(validateRateLimit(0)).toBe('Rate limit must be between 1 and 1000.')
    expect(validateRateLimit(1001)).toBe('Rate limit must be between 1 and 1000.')
  })

  test('blocks invalid and built-in external workflow names', () => {
    expect(validateExternalToolName('my_workflow')).toBeNull()
    expect(validateExternalToolName('MyWorkflow')).toBe(
      'Use 1–64 lowercase letters, numbers, or underscores, starting with a letter.'
    )
    for (const name of BUILTIN_TOOL_NAMES) {
      expect(validateExternalToolName(name)).toBe('This name is reserved by a built-in tool.')
    }
  })

  test('accepts only future expirations within 365 days', () => {
    const now = new Date('2026-07-22T12:00:00.000Z')
    expect(toOptionalExpiryIso('', now)).toEqual({ value: undefined })
    expect(toOptionalExpiryIso('2026-07-21', now)).toEqual({
      error: 'Expiration must be in the future.',
    })
    expect(toOptionalExpiryIso('2027-07-23', now)).toEqual({
      error: 'Expiration cannot be more than 365 days away.',
    })
    expect(toOptionalExpiryIso('2027-07-22', now)).toEqual({
      error: 'Expiration cannot be more than 365 days away.',
    })
    expect(toOptionalExpiryIso('2027-07-21', now).value).toBe(
      '2027-07-21T23:59:59.999Z'
    )
    expect(toOptionalExpiryIso('2026-10-20', now).value).toBe(
      '2026-10-20T23:59:59.999Z'
    )
  })
})
