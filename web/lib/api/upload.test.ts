import { afterEach, describe, expect, test } from 'bun:test'
import { clearTokenCache } from '@/lib/auth/token-cache'
import { xhrPut } from './http'

const originalFetch = globalThis.fetch
const originalXHR = globalThis.XMLHttpRequest
const documentPath = '/backend/knowledge-bases/00000000-0000-4000-8000-000000000001/documents/upload'

afterEach(() => {
  globalThis.fetch = originalFetch
  globalThis.XMLHttpRequest = originalXHR
  clearTokenCache()
})

describe('local uploads', () => {
  for (const path of ['/backend/files/upload', documentPath]) {
    test(`adds a session and scoped headers to ${path}`, async () => {
      const token = ['fixture', btoa(JSON.stringify({ exp: Math.floor(Date.now() / 1000) + 300 })), 'test'].join('.')
      let requested = ''
      globalThis.fetch = (async (input: RequestInfo | URL) => {
        requested = String(input)
        return Response.json({ token })
      }) as typeof fetch
      const sent: Record<string, string> = {}
      const blob = new Blob(['test'])
      globalThis.XMLHttpRequest = class {
        status = 204
        onload = () => {}
        open(method: string, url: string) {
          expect(method).toBe('PUT')
          expect(url).toBe(path)
        }
        setRequestHeader(name: string, value: string) { sent[name] = value }
        send(data: Blob) {
          expect(data).toBe(blob)
          this.onload()
        }
      } as unknown as typeof XMLHttpRequest
      const headers = { 'X-Upload-Token': 'file', 'X-Organization-ID': 'workspace', 'Content-Type': 'text/plain' }
      await xhrPut(path, blob, { ...headers, Authorization: 'ignored', 'X-Extra': 'ignored' })
      expect(requested).toBe('/backend/local/token')
      expect(sent).toEqual({ ...headers, Authorization: `Bearer ${token}` })
    })
  }

  test('rejects unexpected destinations before reading a session', async () => {
    let calls = 0
    globalThis.fetch = (async () => {
      calls++
      return new Response(null, { status: 401 })
    }) as typeof fetch
    for (const path of ['https://example.org/backend/files/upload', '/backend/files/upload?x=1',
      '/backend/other/upload', documentPath.replace('4000', 'invalid')]) {
      await expect(xhrPut(path, new Blob(), {})).rejects.toThrow('Invalid upload destination')
    }
    expect(calls).toBe(0)
  })

  test('honors cancellation before the session exchange', async () => {
    const controller = new AbortController()
    controller.abort()
    await expect(xhrPut(documentPath, new Blob(), {}, undefined, controller.signal)).rejects.toThrow('Upload aborted')
  })
})
