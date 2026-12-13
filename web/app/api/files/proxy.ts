// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { getAuthContext, createBackendHeaders, AuthErrors } from '@/lib/auth/utils'
import { NextResponse } from 'next/server'

/**
 * Shared forwarder for the /api/files/* BFF routes. Every route re-emits the
 * backend error body as raw JSON with the original status — never flattened to
 * a string — so a rate/quota denial keeps its {code, layer, current, limit,
 * reason} envelope for the client's parseDenialEnvelope.
 */
export async function forwardFilesRequest(
  request: Request,
  options: {
    /** Backend path, e.g. `/files/${id}/restore`. Exact — no trailing slash. */
    path: string
    method: string
    /** Forward the incoming JSON body to the backend. */
    forwardBody?: boolean
    /** Query params to append to the backend URL (already filtered). */
    searchParams?: URLSearchParams
    fallbackError: string
    cacheControl?: string
    skipUserFetch?: boolean
  }
): Promise<Response> {
  try {
    const modulexServerUrl = internalApi()
    if (!modulexServerUrl) {
      return NextResponse.json({ error: 'Backend URL not configured' }, { status: 500 })
    }

    const auth = await getAuthContext(request, {
      requireOrganization: true,
      skipUserFetch: options.skipUserFetch,
    })
    if (!auth || !auth.organizationId) {
      return AuthErrors.MissingOrganization()
    }

    const query = options.searchParams?.toString()
    const url = `${modulexServerUrl}${options.path}${query ? `?${query}` : ''}`

    const response = await fetch(url, {
      method: options.method,
      headers: createBackendHeaders(auth),
      ...(options.forwardBody ? { body: JSON.stringify(await request.json()) } : {}),
    })

    if (!response.ok) {
      const text = await response.text().catch(() => '')
      try {
        const json = text ? JSON.parse(text) : { error: options.fallbackError }
        return NextResponse.json(json, { status: response.status })
      } catch {
        return NextResponse.json(
          { error: text || options.fallbackError },
          { status: response.status }
        )
      }
    }

    const data = await response.json()
    return NextResponse.json(data, {
      status: response.status,
      ...(options.cacheControl ? { headers: { 'Cache-Control': options.cacheControl } } : {}),
    })
  } catch (error) {
    console.error(`Files API error (${options.method} ${options.path}):`, error)
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 })
  }
}
