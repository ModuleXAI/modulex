import { forwardFilesRequest } from '@/app/api/files/proxy'
import { NextRequest } from 'next/server'

// List files (scope=active|archived, optional folder filter, paginated)
export async function GET(request: NextRequest) {
  const { searchParams } = new URL(request.url)
  const forwarded = new URLSearchParams()
  for (const key of ['scope', 'folder_id', 'page', 'page_size']) {
    const value = searchParams.get(key)
    if (value) forwarded.set(key, value)
  }

  return forwardFilesRequest(request, {
    path: '/files',
    method: 'GET',
    searchParams: forwarded,
    fallbackError: 'Failed to fetch files',
    cacheControl: 'private, no-store',
    skipUserFetch: true,
  })
}
