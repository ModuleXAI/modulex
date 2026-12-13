import { forwardProjectsRequest, NO_STORE } from '@/app/api/projects/proxy'
import { NextRequest } from 'next/server'

// The tokens usable in an endpoint's assistant_config.pinned_arguments, with
// their copy. Served rather than hardcoded in the form so the runtime resolver
// and the picker cannot disagree about what resolves.
export async function GET(request: NextRequest) {
  return forwardProjectsRequest(request, {
    path: '/projects/pinned-argument-placeholders',
    method: 'GET',
    fallbackError: 'Failed to load pinned argument placeholders',
    cacheControl: NO_STORE,
  })
}
