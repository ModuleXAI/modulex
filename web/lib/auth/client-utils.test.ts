// Modified for the self-hosted version of ModuleX.
import { afterEach, describe, expect, test } from 'bun:test'
import { getClientAuthToken } from './client-utils'

const originalFetch = globalThis.fetch

afterEach(() => {
  globalThis.fetch = originalFetch
})

describe('getClientAuthToken', () => {
  test('exchanges the local HttpOnly cookie for an ephemeral token', async () => {
    let calls = 0
    globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
      expect(input).toBe('/backend/local/token')
      expect(init).toEqual({ method: 'POST', credentials: 'same-origin', cache: 'no-store' })
      calls++
      return Response.json({ token: 'test-session' })
    }) as typeof fetch
    expect(await Promise.all([getClientAuthToken(), getClientAuthToken()]))
      .toEqual(['test-session', 'test-session'])
    expect(calls).toBe(1)
    await getClientAuthToken()
    expect(calls).toBe(2)
  })

  test('gives up immediately on an expired session', async () => {
    let calls = 0
    globalThis.fetch = (async () => {
      calls++
      return new Response(null, { status: 401 })
    }) as typeof fetch
    expect(await getClientAuthToken()).toBeNull()
    expect(calls).toBe(1)
  })

  test('retries a temporary failure once', async () => {
    let calls = 0
    globalThis.fetch = (async () => {
      if (!calls++) return new Response(null, { status: 503 })
      return Response.json({ token: 'recovered' })
    }) as typeof fetch
    expect(await getClientAuthToken({ retryDelayMs: 1 })).toBe('recovered')
    expect(calls).toBe(2)
  })
})
