import { forwardProjectsRequest } from '@/app/api/projects/proxy'
import { NextRequest } from 'next/server'

// Update the auth verifier. The provider is fixed at creation; only its
// coordinates (issuer, jwks_uri, audience, aud_policy, algorithms, leeway) move.
export async function PATCH(request: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params
  return forwardProjectsRequest(request, {
    path: `/projects/${id}/verifier`,
    method: 'PATCH',
    forwardBody: true,
    fallbackError: 'Failed to update authentication settings',
  })
}
