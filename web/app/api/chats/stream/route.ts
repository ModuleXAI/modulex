// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { getAuthContext, createBackendHeaders, AuthErrors } from '@/lib/auth/utils'
import { NextRequest } from 'next/server'

/**
 * GET /api/chats/stream
 * Server-Sent Events (SSE) endpoint for real-time chat updates
 * Streams events from the backend to the client
 */
export async function GET(request: NextRequest) {
  // Create an AbortController to properly handle connection cleanup
  const abortController = new AbortController()

  // When client disconnects, abort the backend connection
  request.signal.addEventListener('abort', () => {
    abortController.abort()
  })

  try {
    const modulexServerUrl = internalApi()
    if (!modulexServerUrl) {
      console.error('[SSE Route] Backend URL not configured')
      return new Response('Backend URL not configured', { status: 500 })
    }

    const auth = await getAuthContext(request, { requireOrganization: true, skipUserFetch: true })

    if (!auth || !auth.organizationId) {
      console.error('[SSE Route] Missing organization or auth')
      return new Response('Missing organization', { status: 401 })
    }

    const backendUrl = `${modulexServerUrl}/chats/stream`
    const headers = createBackendHeaders(auth) as Record<string, string>

    // Forward the SSE connection to the backend with our abort controller
    const backendResponse = await fetch(backendUrl, {
      method: 'GET',
      headers,
      signal: abortController.signal,
    })

    if (!backendResponse.ok) {
      const errorText = await backendResponse.text().catch(() => 'Unknown error')
      console.error('[SSE Route] Backend error:', backendResponse.status, errorText)
      return new Response(`Failed to connect to backend SSE: ${errorText}`, { status: backendResponse.status })
    }

    // Check if the backend response is actually a stream
    if (!backendResponse.body) {
      console.error('[SSE Route] Backend did not return a stream')
      return new Response('Backend did not return a stream', { status: 500 })
    }

    // Forward the SSE stream from backend to client
    // Note: This is a long-lived connection for chat list updates, so keep-alive is appropriate
    return new Response(backendResponse.body, {
      headers: {
        'Content-Type': 'text/event-stream',
        'Cache-Control': 'no-cache, no-transform',
        'Connection': 'keep-alive',
        'X-Accel-Buffering': 'no', // Disable buffering in nginx
      },
    })
  } catch (error) {
    // Don't log abort errors as they're expected when client disconnects
    if (error instanceof Error && error.name === 'AbortError') {
      return new Response('Connection closed', { status: 499 })
    }
    console.error('[SSE Route] Error:', error)
    return new Response('Internal server error', { status: 500 })
  }
}

// Disable static generation for this route
export const dynamic = 'force-dynamic'
// Use Node.js runtime instead of edge for better Clerk compatibility
export const runtime = 'nodejs'
