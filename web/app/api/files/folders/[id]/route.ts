import { forwardFilesRequest } from '@/app/api/files/proxy'
import { NextRequest } from 'next/server'

// Rename (name) or re-parent (parent_id + reparent: true) a folder
export async function PATCH(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  const { id } = await params
  return forwardFilesRequest(request, {
    path: `/files/folders/${id}`,
    method: 'PATCH',
    forwardBody: true,
    fallbackError: 'Failed to update folder',
  })
}

// Soft-delete a folder (and its contents)
export async function DELETE(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  const { id } = await params
  return forwardFilesRequest(request, {
    path: `/files/folders/${id}`,
    method: 'DELETE',
    fallbackError: 'Failed to archive folder',
  })
}
