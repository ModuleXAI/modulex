import { forwardProjectsRequest, NO_STORE, pickSearchParams } from '@/app/api/projects/proxy'
import { NextRequest } from 'next/server'

/**
 * Request log read API. The `project_request_logs` table is written today but
 * the read endpoint is a pending backend follow-up (brief §5), so this forwards
 * to the shape we asked for and the Logs tab degrades to an explicit
 * "not available yet" state on a 404/405 rather than an error toast.
 *
 * Filters forwarded (the set the Logs tab actually uses): endpoint_id,
 * status_class (2xx/4xx/5xx), external_user_id, since, until, limit, offset.
 */
export async function GET(request: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params
  return forwardProjectsRequest(request, {
    path: `/projects/${id}/logs`,
    method: 'GET',
    searchParams: pickSearchParams(request, [
      'endpoint_id',
      'status_class',
      'external_user_id',
      'since',
      'until',
      'limit',
      'offset',
    ]),
    fallbackError: 'Failed to load request logs',
    cacheControl: NO_STORE,
    skipUserFetch: true,
  })
}
