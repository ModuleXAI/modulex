// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { getAuthContext, createBackendHeaders } from '@/lib/auth/utils'
import { NextRequest } from 'next/server'

/**
 * GET /api/workflows/listen/[runningId]
 * Server-Sent Events (SSE) endpoint for listening to running workflow updates
 * Streams events from the backend to the client
 */
export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ runningId: string }> }
) {
  // Create an AbortController to properly handle connection cleanup
  const abortController = new AbortController()

  // When client disconnects, abort the backend connection
  request.signal.addEventListener('abort', () => {
    abortController.abort()
  })

  try {
    const modulexServerUrl = internalApi()
    if (!modulexServerUrl) {
      console.error('[Workflow SSE Route] Backend URL not configured')
      return new Response('Backend URL not configured', { status: 500 })
    }

    const auth = await getAuthContext(request, { requireOrganization: true, skipUserFetch: true })

    if (!auth || !auth.organizationId) {
      console.error('[Workflow SSE Route] Missing organization or auth')
      return new Response('Missing organization', { status: 401 })
    }

    const { runningId } = await params

    const backendUrl = `${modulexServerUrl}/workflows/listen/${runningId}`
    const headers = createBackendHeaders(auth)

    // Forward the SSE connection to the backend with our abort controller
    const backendResponse = await fetch(backendUrl, {
      method: 'GET',
      headers,
      signal: abortController.signal,
    })

    if (!backendResponse.ok) {
      const errorText = await backendResponse.text().catch(() => 'Unknown error')
      console.error('[Workflow SSE Route] Backend error:', backendResponse.status, errorText)
      return new Response(`Failed to connect to backend SSE: ${errorText}`, { status: backendResponse.status })
    }

    // Check if the backend response is actually a stream
    if (!backendResponse.body) {
      console.error('[Workflow SSE Route] Backend did not return a stream')
      return new Response('Backend did not return a stream', { status: 500 })
    }

    // Forward the backend SSE stream straight through to the client.
    // (Previously piped through a no-op TransformStream that allocated a
    // TextDecoder per chunk only to log a 'done' marker — pure overhead.)
    return new Response(backendResponse.body, {
      headers: {
        'Content-Type': 'text/event-stream',
        'Cache-Control': 'no-cache, no-transform',
        'Connection': 'close', // Important: close connection after stream ends
        'X-Accel-Buffering': 'no', // Disable buffering in nginx
      },
    })
  } catch (error) {
    // Don't log abort errors as they're expected when client disconnects
    if (error instanceof Error && error.name === 'AbortError') {
      return new Response('Connection closed', { status: 499 })
    }
    console.error('[Workflow SSE Route] Error:', error)
    return new Response('Internal server error', { status: 500 })
  }
}

// Disable static generation for this route
export const dynamic = 'force-dynamic'
// Use Node.js runtime for better Clerk compatibility
export const runtime = 'nodejs'
