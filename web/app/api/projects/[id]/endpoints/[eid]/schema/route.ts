import { forwardProjectsRequest, NO_STORE } from '@/app/api/projects/proxy'
import { NextRequest } from 'next/server'

/**
 * The endpoint's live request contract. Resolved fresh on every call through the
 * runtime's own snapshot — a `live`-bound endpoint follows whichever deployment
 * is active, so this is deliberately not cached beyond the app cache.
 *
 * 400 not_a_workflow_endpoint (assistants have no request schema) and 503
 * endpoint_unavailable (no live deployment) are both real states the UI renders,
 * not failures.
 */
export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ id: string; eid: string }> }
) {
  const { id, eid } = await params
  return forwardProjectsRequest(request, {
    path: `/projects/${id}/endpoints/${eid}/schema`,
    method: 'GET',
    fallbackError: 'Failed to load the request schema',
    cacheControl: NO_STORE,
    skipUserFetch: true,
  })
}
