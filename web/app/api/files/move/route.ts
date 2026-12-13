import { forwardFilesRequest } from '@/app/api/files/proxy'
import { NextRequest } from 'next/server'

// Move files/folders to a target folder (target_folder_id omitted/null = root)
export async function POST(request: NextRequest) {
  return forwardFilesRequest(request, {
    path: '/files/move',
    method: 'POST',
    forwardBody: true,
    fallbackError: 'Failed to move items',
  })
}
