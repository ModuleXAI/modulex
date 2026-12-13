import { forwardProjectsRequest } from '@/app/api/projects/proxy'
import { NextRequest } from 'next/server'

// Kind is immutable after creation; everything else on the endpoint is patchable.
export async function PATCH(
  request: NextRequest,
  { params }: { params: Promise<{ id: string; eid: string }> }
) {
  const { id, eid } = await params
  return forwardProjectsRequest(request, {
    path: `/projects/${id}/endpoints/${eid}`,
    method: 'PATCH',
    forwardBody: true,
    fallbackError: 'Failed to update endpoint',
  })
}

export async function DELETE(
  request: NextRequest,
  { params }: { params: Promise<{ id: string; eid: string }> }
) {
  const { id, eid } = await params
  return forwardProjectsRequest(request, {
    path: `/projects/${id}/endpoints/${eid}`,
    method: 'DELETE',
    fallbackError: 'Failed to delete endpoint',
  })
}
