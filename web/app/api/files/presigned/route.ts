import { forwardFilesRequest } from '@/app/api/files/proxy'
import { NextRequest } from 'next/server'

// Mint a short-lived signed URL for direct-to-storage file upload.
// A 501 (cloud storage not configured) passes through — there is no buffered
// fallback for Files; the client surfaces uploads as unavailable.
export async function POST(request: NextRequest) {
  return forwardFilesRequest(request, {
    path: '/files/presigned',
    method: 'POST',
    forwardBody: true,
    fallbackError: 'Failed to presign file upload',
  })
}
