// Modified for ModuleX Community.

import { internalApi } from '@/lib/backend'
import { getAuthContext, createBackendHeaders, AuthErrors } from '@/lib/auth/utils'
import { NextResponse } from 'next/server'

/**
 * Shared forwarder for the /api/projects/* BFF routes. Every admin route on the
 * backend is `organization_admin_required` — a normal Clerk session plus
 * X-Organization-ID, same as the rest of the app.
 *
 * Error bodies are re-emitted as raw JSON with the original status, never
 * flattened to a string, so both envelopes survive to the client: the rate /
 * quota `DenialEnvelope` (403 with key "projects") and the service-error
 * `{detail: {code, message}}` the Projects API uses for slug_conflict,
 * endpoint_name_conflict, custom_domain_conflict and friends.
 */
export async function forwardProjectsRequest(
  request: Request,
  options: {
    /** Backend path, e.g. `/projects/${id}/endpoints`. Exact — no trailing slash. */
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

    // 204 carries no body; .json() on it throws.
    if (response.status === 204) {
      return new NextResponse(null, { status: 204 })
    }

    const data = await response.json()
    return NextResponse.json(data, {
      status: response.status,
      ...(options.cacheControl ? { headers: { 'Cache-Control': options.cacheControl } } : {}),
    })
  } catch (error) {
    console.error(`Projects API error (${options.method} ${options.path}):`, error)
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 })
  }
}

/** App cache owns freshness; no HTTP SWR layer that could mask a project write. */
export const NO_STORE = 'private, no-store'

/** Copy a fixed allowlist of query params through to the backend. */
export function pickSearchParams(request: Request, keys: string[]): URLSearchParams {
  const incoming = new URL(request.url).searchParams
  const out = new URLSearchParams()
  for (const key of keys) {
    const value = incoming.get(key)
    if (value !== null && value !== '') out.set(key, value)
  }
  return out
}
