import { forwardProjectsRequest } from '@/app/api/projects/proxy'
import { NextRequest } from 'next/server'

// Revoke a credential from the endpoint's allowlist
export async function DELETE(
  request: NextRequest,
  { params }: { params: Promise<{ id: string; eid: string; credentialId: string }> }
) {
  const { id, eid, credentialId } = await params
  return forwardProjectsRequest(request, {
    path: `/projects/${id}/endpoints/${eid}/credentials/${credentialId}`,
    method: 'DELETE',
    fallbackError: 'Failed to revoke credential',
  })
}
