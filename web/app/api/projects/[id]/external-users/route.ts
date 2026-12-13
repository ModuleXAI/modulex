import { forwardProjectsRequest, NO_STORE, pickSearchParams } from '@/app/api/projects/proxy'
import { NextRequest } from 'next/server'

// The project's external end-users. Rows appear as end-users call the project —
// there is no import step, so this is read-only.
export async function GET(request: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params
  return forwardProjectsRequest(request, {
    path: `/projects/${id}/external-users`,
    method: 'GET',
    searchParams: pickSearchParams(request, ['limit', 'offset']),
    fallbackError: 'Failed to load external users',
    cacheControl: NO_STORE,
    skipUserFetch: true,
  })
}
