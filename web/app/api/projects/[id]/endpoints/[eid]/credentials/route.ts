import { forwardProjectsRequest, NO_STORE } from '@/app/api/projects/proxy'
import { NextRequest } from 'next/server'

// The endpoint's credential allowlist — the whole capability envelope for an
// assistant endpoint. External users cannot add to it.
export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ id: string; eid: string }> }
) {
  const { id, eid } = await params
  return forwardProjectsRequest(request, {
    path: `/projects/${id}/endpoints/${eid}/credentials`,
    method: 'GET',
    fallbackError: 'Failed to load granted credentials',
    cacheControl: NO_STORE,
    skipUserFetch: true,
  })
}

// Attach {credential_id} — 404 credential_not_found, 409 credential_already_granted
export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ id: string; eid: string }> }
) {
  const { id, eid } = await params
  return forwardProjectsRequest(request, {
    path: `/projects/${id}/endpoints/${eid}/credentials`,
    method: 'POST',
    forwardBody: true,
    fallbackError: 'Failed to grant credential',
  })
}
