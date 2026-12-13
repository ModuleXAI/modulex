// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { getAuthContext, createBackendHeaders } from '@/lib/auth/utils'
import { NextRequest } from 'next/server'

/**
 * GET /api/composer/chat/{id}/listen/{runId}
 * Server-Sent Events (SSE) endpoint for real-time composer updates
 * Streams events from the backend to the client
 */
export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ id: string; runId: string }> }
) {
  const abortController = new AbortController()

  request.signal.addEventListener('abort', () => {
    abortController.abort()
  })

  try {
    const { id, runId } = await params
    const modulexServerUrl = internalApi()
    if (!modulexServerUrl) {
      console.error('[Composer SSE Route] Backend URL not configured')
      return new Response('Backend URL not configured', { status: 500 })
    }

    const auth = await getAuthContext(request, { requireOrganization: true, skipUserFetch: true })
    if (!auth || !auth.organizationId) {
      console.error('[Composer SSE Route] Missing organization or auth')
      return new Response('Missing organization', { status: 401 })
    }

    const backendUrl = `${modulexServerUrl}/composer/chat/${id}/listen/${runId}`
    const headers = createBackendHeaders(auth) as Record<string, string>

    const backendResponse = await fetch(backendUrl, {
      method: 'GET',
      headers,
      signal: abortController.signal,
    })

    if (!backendResponse.ok) {
      const errorText = await backendResponse.text().catch(() => 'Unknown error')
      console.error('[Composer SSE Route] Backend error:', backendResponse.status, errorText)
      return new Response(`Failed to connect to backend SSE: ${errorText}`, {
        status: backendResponse.status,
      })
    }

    if (!backendResponse.body) {
      console.error('[Composer SSE Route] Backend did not return a stream')
      return new Response('Backend did not return a stream', { status: 500 })
    }

    return new Response(backendResponse.body, {
      headers: {
        'Content-Type': 'text/event-stream',
        'Cache-Control': 'no-cache, no-transform',
        Connection: 'keep-alive',
        'X-Accel-Buffering': 'no',
      },
    })
  } catch (error) {
    if (error instanceof Error && error.name === 'AbortError') {
      return new Response('Connection closed', { status: 499 })
    }
    console.error('[Composer SSE Route] Error:', error)
    return new Response('Internal server error', { status: 500 })
  }
}

export const dynamic = 'force-dynamic'
export const runtime = 'nodejs'
