import { NextResponse } from 'next/server'

/**
 * A JSON 404 for any `/api/*` path no route handler claims.
 *
 * Production does not apply the 404 status to non-GET requests, so an unmatched
 * path answered `200 text/html` — the application shell — for POST, PUT, PATCH
 * and DELETE, while GET on the same path correctly returned 404. Identical body
 * lengths, only the status differing. A caller that checked `response.ok` saw
 * success, and parsing the body threw `Unexpected token '<'`, which reads as a
 * malformed payload rather than a missing route. Custom-domain verification
 * shipped broken for exactly that reason and nothing noticed for weeks.
 *
 * This does not shadow the existing subtrees: the App Router resolves static
 * segments before dynamic ones and dynamic before a catch-all, so a catch-all at
 * the root of `/api` is only reached once everything else has declined.
 *
 * `OPTIONS` is included deliberately. Nothing in this app serves a preflight —
 * there are no other OPTIONS handlers among the route methods under `app/api`,
 * no `Access-Control-*` headers anywhere, and the middleware's OPTIONS branch
 * only skips auth and calls `next()` rather than answering. So there is no
 * permissive preflight to preserve, and a preflight for a path that does not
 * exist should say so.
 *
 * `HEAD` is derived from `GET` by the framework and needs no export.
 */
function unmatched(request: Request): NextResponse {
  const { pathname } = new URL(request.url)
  return NextResponse.json(
    {
      error: 'Not found',
      detail: `No API route handles ${request.method} ${pathname}`,
    },
    { status: 404 }
  )
}

export const GET = unmatched
export const POST = unmatched
export const PUT = unmatched
export const PATCH = unmatched
export const DELETE = unmatched
export const OPTIONS = unmatched
