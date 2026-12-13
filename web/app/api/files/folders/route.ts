import { forwardFilesRequest } from '@/app/api/files/proxy'
import { NextRequest } from 'next/server'

// List folders (scope=active|archived)
export async function GET(request: NextRequest) {
  const { searchParams } = new URL(request.url)
  const forwarded = new URLSearchParams()
  const scope = searchParams.get('scope')
  if (scope) forwarded.set('scope', scope)

  return forwardFilesRequest(request, {
    path: '/files/folders',
    method: 'GET',
    searchParams: forwarded,
    fallbackError: 'Failed to fetch folders',
    cacheControl: 'private, no-store',
    skipUserFetch: true,
  })
}

// Create a folder
export async function POST(request: NextRequest) {
  return forwardFilesRequest(request, {
    path: '/files/folders',
    method: 'POST',
    forwardBody: true,
    fallbackError: 'Failed to create folder',
  })
}
