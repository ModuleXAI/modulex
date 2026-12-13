import { forwardFilesRequest } from '@/app/api/files/proxy'
import { NextRequest } from 'next/server'

// Rename a file
export async function PATCH(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  const { id } = await params
  return forwardFilesRequest(request, {
    path: `/files/${id}`,
    method: 'PATCH',
    forwardBody: true,
    fallbackError: 'Failed to rename file',
  })
}

// Soft-delete a file
export async function DELETE(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  const { id } = await params
  return forwardFilesRequest(request, {
    path: `/files/${id}`,
    method: 'DELETE',
    fallbackError: 'Failed to archive file',
  })
}
