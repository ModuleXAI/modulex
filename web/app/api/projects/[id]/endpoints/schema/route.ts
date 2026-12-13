import { forwardProjectsRequest, NO_STORE, pickSearchParams } from '@/app/api/projects/proxy'
import { NextRequest } from 'next/server'

/**
 * Dry-run request contract for a binding that has no endpoint row yet, so the
 * create dialog previews the same contract the saved route serves.
 *
 * Static segment, so it never shadows `[eid]` — that path takes a UUID, and an
 * endpoint literally named "schema" is addressed by id, not name.
 *
 * `pinned_deployment_id` is only forwarded when present; sending it alongside
 * `binding_mode=live` is a 400 (pinned_deployment_not_allowed), and the caller
 * is responsible for omitting it.
 */
export async function GET(request: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params
  return forwardProjectsRequest(request, {
    path: `/projects/${id}/endpoints/schema`,
    method: 'GET',
    searchParams: pickSearchParams(request, [
      'workflow_id',
      'binding_mode',
      'pinned_deployment_id',
    ]),
    fallbackError: 'Failed to load the request schema',
    cacheControl: NO_STORE,
    skipUserFetch: true,
  })
}
