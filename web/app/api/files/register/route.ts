import { forwardFilesRequest } from '@/app/api/files/proxy'
import { NextRequest } from 'next/server'

// Finalize a direct-uploaded object as a file (idempotent on the storage key)
export async function POST(request: NextRequest) {
  return forwardFilesRequest(request, {
    path: '/files/register',
    method: 'POST',
    forwardBody: true,
    fallbackError: 'Failed to register file',
  })
}
