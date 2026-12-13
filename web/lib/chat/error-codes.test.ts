import { describe, expect, it } from 'bun:test'
import { isRetryableErrorCode } from './error-codes'

describe('isRetryableErrorCode', () => {
  it('returns true for the transient-provider set', () => {
    expect(isRetryableErrorCode('rate_limited')).toBe(true)
    expect(isRetryableErrorCode('upstream_timeout')).toBe(true)
    expect(isRetryableErrorCode('upstream_unavailable')).toBe(true)
  })

  it('returns false for soft / non-retryable codes', () => {
    expect(isRetryableErrorCode('timeout')).toBe(false)
    expect(isRetryableErrorCode('context_overflow')).toBe(false)
    expect(isRetryableErrorCode('model_refusal')).toBe(false)
    expect(isRetryableErrorCode('internal')).toBe(false)
  })

  it('treats missing / unknown code as non-retryable (backward compatible)', () => {
    expect(isRetryableErrorCode(null)).toBe(false)
    expect(isRetryableErrorCode(undefined)).toBe(false)
    expect(isRetryableErrorCode('')).toBe(false)
    expect(isRetryableErrorCode('something_new')).toBe(false)
  })
})
