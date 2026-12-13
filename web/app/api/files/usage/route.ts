import { forwardFilesRequest } from '@/app/api/files/proxy'
import { NextRequest } from 'next/server'

// Org storage usage vs plan cap. The backend endpoint may not exist yet — a 404
// passes through and the client hides the meter.
export async function GET(request: NextRequest) {
  return forwardFilesRequest(request, {
    path: '/files/usage',
    method: 'GET',
    fallbackError: 'Failed to fetch storage usage',
    cacheControl: 'private, no-store',
    skipUserFetch: true,
  })
}
