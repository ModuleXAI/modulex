import { forwardProjectsRequest, NO_STORE } from '@/app/api/projects/proxy'
import { NextRequest } from 'next/server'

// List the organization's projects
export async function GET(request: NextRequest) {
  return forwardProjectsRequest(request, {
    path: '/projects',
    method: 'GET',
    fallbackError: 'Failed to load projects',
    cacheControl: NO_STORE,
    skipUserFetch: true,
  })
}

// Create a project (409 slug_conflict, 403 DenialEnvelope on the plan quota)
export async function POST(request: NextRequest) {
  return forwardProjectsRequest(request, {
    path: '/projects',
    method: 'POST',
    forwardBody: true,
    fallbackError: 'Failed to create project',
  })
}
