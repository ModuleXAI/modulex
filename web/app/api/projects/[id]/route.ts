import { forwardProjectsRequest, NO_STORE } from '@/app/api/projects/proxy'
import { NextRequest } from 'next/server'

// Project detail — includes the embedded verifier
export async function GET(request: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params
  return forwardProjectsRequest(request, {
    path: `/projects/${id}`,
    method: 'GET',
    fallbackError: 'Failed to load project',
    cacheControl: NO_STORE,
    skipUserFetch: true,
  })
}

// Update name/description/logo/custom domain/settings
export async function PATCH(request: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params
  return forwardProjectsRequest(request, {
    path: `/projects/${id}`,
    method: 'PATCH',
    forwardBody: true,
    fallbackError: 'Failed to update project',
  })
}

// Soft delete. The hostname is NOT released; the slug is freed.
export async function DELETE(request: NextRequest, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params
  return forwardProjectsRequest(request, {
    path: `/projects/${id}`,
    method: 'DELETE',
    fallbackError: 'Failed to delete project',
  })
}
