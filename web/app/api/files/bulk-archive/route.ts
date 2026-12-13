import { forwardFilesRequest } from '@/app/api/files/proxy'
import { NextRequest } from 'next/server'

// Soft-delete a selection of files/folders
export async function POST(request: NextRequest) {
  return forwardFilesRequest(request, {
    path: '/files/bulk-archive',
    method: 'POST',
    forwardBody: true,
    fallbackError: 'Failed to archive items',
  })
}
