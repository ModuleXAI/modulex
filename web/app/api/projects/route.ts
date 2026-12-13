// Modified for the self-hosted version of ModuleX.
import { forwardProjectsRequest, NO_STORE, pickSearchParams } from '@/app/api/projects/proxy'
import { NextRequest } from 'next/server'

// List the organization's projects
export async function GET(request: NextRequest) {
  return forwardProjectsRequest(request, {
    path: '/projects',
    method: 'GET',
    searchParams: pickSearchParams(request, ['include_hosting']),
    fallbackError: 'Failed to load projects',
    cacheControl: NO_STORE,
    skipUserFetch: true,
  })
}

// Create a project in the current workspace.
export async function POST(request: NextRequest) {
  return forwardProjectsRequest(request, {
    path: '/projects',
    method: 'POST',
    forwardBody: true,
    fallbackError: 'Failed to create project',
  })
}
