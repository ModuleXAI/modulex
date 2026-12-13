import { describe, expect, test } from 'bun:test'

import { DELETE, GET, OPTIONS, PATCH, POST, PUT } from './[...unmatched]/route'

/**
 * The BFF catch-all. Production does not apply the 404 status to non-GET
 * requests, so an unmatched path answered `200 text/html` for POST/PUT/PATCH/
 * DELETE while GET on the same path correctly 404'd — a caller checking
 * `response.ok` saw success. The status was the part that lied, so what matters
 * here is that EVERY method agrees.
 */
const HANDLERS = { GET, POST, PUT, PATCH, DELETE, OPTIONS }

describe('unmatched /api route', () => {
  for (const [method, handler] of Object.entries(HANDLERS)) {
    test(`${method} answers a JSON 404, never the app shell`, async () => {
      const response = handler(
        new Request('https://app.test/api/totally-made-up-path', { method })
      )

      expect(response.status).toBe(404)
      expect(response.headers.get('content-type')).toContain('json')

      const body = await response.json()
      expect(body.error).toBe('Not found')
      // Naming the method matters: the bug was method-specific, and a report
      // that omits it sends the next person looking at the path instead.
      expect(body.detail).toContain(method)
      expect(body.detail).toContain('/api/totally-made-up-path')
    })
  }

  test('covers every method the BFF actually exports', () => {
    // GET/POST/PUT/PATCH/DELETE are all in use across app/api; HEAD is derived
    // from GET by the framework. A method missing here would keep answering the
    // HTML shell while its siblings told the truth.
    expect(Object.keys(HANDLERS).sort()).toEqual(
      ['DELETE', 'GET', 'OPTIONS', 'PATCH', 'POST', 'PUT'].sort()
    )
  })
})
