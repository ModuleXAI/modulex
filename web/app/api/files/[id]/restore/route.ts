import { forwardFilesRequest } from '@/app/api/files/proxy'
import { NextRequest } from 'next/server'

// Restore a soft-deleted file
export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  const { id } = await params
  return forwardFilesRequest(request, {
    path: `/files/${id}/restore`,
    method: 'POST',
    fallbackError: 'Failed to restore file',
  })
}
