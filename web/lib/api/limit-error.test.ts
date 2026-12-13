import { describe, expect, test } from 'bun:test'

import {
  WorkspaceLimitError,
  isWorkspaceLimitError,
  parseDenialEnvelope,
} from './limit-error'

function res(status: number, headers?: Record<string, string>): Response {
  return new Response(null, { status, headers })
}

describe('parseDenialEnvelope', () => {
  test('returns null for non-denial statuses', () => {
    expect(parseDenialEnvelope(res(200), {})).toBeNull()
    expect(parseDenialEnvelope(res(400), { detail: 'bad request' })).toBeNull()
    expect(parseDenialEnvelope(res(409), { detail: 'busy' })).toBeNull()
    expect(parseDenialEnvelope(res(500), {})).toBeNull()
  })

  test('parses a FastAPI-wrapped envelope under detail (403 quota)', () => {
    const denial = parseDenialEnvelope(res(403), {
      detail: { code: 'quota_exceeded', layer: 'quota', key: 'kb', current: 3, limit: 3 },
    })
    expect(denial!.status).toBe(403)
    expect(denial!.code).toBe('quota_exceeded')
    expect(denial!.layer).toBe('quota')
    expect(denial!.current).toBe(3)
    expect(denial!.limit).toBe(3)
  })

  test('tolerates a bare string detail', () => {
    const denial = parseDenialEnvelope(res(403), { detail: 'You are out of seats' })
    expect(denial!.status).toBe(403)
    expect(denial!.reason).toBe('You are out of seats')
    expect(denial!.layer).toBe('quota')
  })

  test('reads rate headers and derives the rate layer for a 429', () => {
    const denial = parseDenialEnvelope(
      res(429, {
        'Retry-After': '30',
        'X-RateLimit-Limit': '100',
        'X-RateLimit-Remaining': '0',
        'X-RateLimit-Reset': '1750000000',
      }),
      { code: 'rate_limit_exceeded', layer: 'rate', key: 'sync_exec' },
    )
    expect(denial!.status).toBe(429)
    expect(denial!.code).toBe('rate_limit_exceeded')
    expect(denial!.rate).toEqual({
      limit: 100,
      remaining: 0,
      reset: 1750000000,
      retryAfter: 30,
    })
  })

  test('synthesizes a denial for an empty 429 body (still no plain string)', () => {
    const denial = parseDenialEnvelope(res(429, { 'Retry-After': '60' }), null)
    expect(denial).toBeInstanceOf(WorkspaceLimitError)
    expect(denial!.status).toBe(429)
    expect(denial!.layer).toBe('rate')
    expect(denial!.rate?.retryAfter).toBe(60)
    // Unknown code is acceptable; the CTA mapper falls back on layer/status.
    expect(denial!.code).toBeNull()
  })

  test('never collapses a 403 with an empty body to null', () => {
    expect(parseDenialEnvelope(res(403), null)).toBeInstanceOf(WorkspaceLimitError)
  })

  test('leaves provider errors outside workspace policy', () => {
    expect(parseDenialEnvelope(res(402), {})).toBeNull()
  })
})
