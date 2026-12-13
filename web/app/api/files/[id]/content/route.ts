import { forwardFilesRequest } from '@/app/api/files/proxy'
import { NextRequest } from 'next/server'

// Overwrite a file's content with a freshly direct-uploaded object
// (body is { upload_token } — the second presign→PUT→finalize flow)
export async function PUT(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  const { id } = await params
  return forwardFilesRequest(request, {
    path: `/files/${id}/content`,
    method: 'PUT',
    forwardBody: true,
    fallbackError: 'Failed to replace file content',
  })
}
