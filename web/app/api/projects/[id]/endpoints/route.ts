import { forwardProjectsRequest, NO_STORE } from '@/app/api/projects/proxy'
import { NextRequest } from 'next/server'

export async function GET(request: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params
  return forwardProjectsRequest(request, {
    path: `/projects/${id}/endpoints`,
    method: 'GET',
    fallbackError: 'Failed to load endpoints',
    cacheControl: NO_STORE,
    skipUserFetch: true,
  })
}

// Create an endpoint (409 endpoint_name_conflict — names are unique per project)
export async function POST(request: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params
  return forwardProjectsRequest(request, {
    path: `/projects/${id}/endpoints`,
    method: 'POST',
    forwardBody: true,
    fallbackError: 'Failed to create endpoint',
  })
}
