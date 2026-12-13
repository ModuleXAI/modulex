import { forwardProjectsRequest } from '@/app/api/projects/proxy'
import { NextRequest } from 'next/server'

/**
 * Check the project's DNS and, when it passes, queue the domain for binding.
 *
 * Without this route the request fell through to the App Router and came back as
 * the application's HTML shell with a 200 — so the UI saw a success, pressed on,
 * and the project could never leave `pending`. The backend requires both a Clerk
 * bearer token and `X-Organization-ID` (omitting the second is a 400); the
 * shared forwarder supplies both.
 *
 * No body: the endpoint reads the domain off the stored project.
 */
export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  const { id } = await params
  return forwardProjectsRequest(request, {
    path: `/projects/${id}/custom-domain/verify`,
    method: 'POST',
    fallbackError: 'Failed to check the domain',
  })
}
