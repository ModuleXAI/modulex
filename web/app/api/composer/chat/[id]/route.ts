// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { getAuthContext, createBackendHeaders } from '@/lib/auth/utils'
import { NextRequest, NextResponse } from 'next/server'

/**
 * GET /api/composer/chat/{id}
 * Get chat details with all messages
 */
export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  try {
    const { id } = await params
    const modulexServerUrl = internalApi()
    if (!modulexServerUrl) {
      return NextResponse.json({ message: 'Backend URL not configured' }, { status: 500 })
    }

    const auth = await getAuthContext(request, { requireOrganization: true, skipUserFetch: true })
    if (!auth || !auth.organizationId) {
      return NextResponse.json({ message: 'Missing organization' }, { status: 401 })
    }

    const headers = createBackendHeaders(auth) as Record<string, string>

    const backendResponse = await fetch(`${modulexServerUrl}/composer/chat/${id}`, {
      method: 'GET',
      headers,
    })

    if (!backendResponse.ok) {
      const errorText = await backendResponse.text().catch(() => 'Unknown error')
      return NextResponse.json(
        { message: `Backend error: ${errorText}` },
        { status: backendResponse.status }
      )
    }

    const data = await backendResponse.json()
    return NextResponse.json(data)
  } catch (error) {
    console.error('[Composer Chat Get Route] Error:', error)
    return NextResponse.json(
      { message: 'Internal server error' },
      { status: 500 }
    )
  }
}

/**
 * DELETE /api/composer/chat/{id}
 * Delete a composer chat
 */
export async function DELETE(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  try {
    const { id } = await params
    const { searchParams } = new URL(request.url)
    const permanent = searchParams.get('permanent') || 'false'

    const modulexServerUrl = internalApi()
    if (!modulexServerUrl) {
      return NextResponse.json({ message: 'Backend URL not configured' }, { status: 500 })
    }

    const auth = await getAuthContext(request, { requireOrganization: true })
    if (!auth || !auth.organizationId) {
      return NextResponse.json({ message: 'Missing organization' }, { status: 401 })
    }

    const headers = createBackendHeaders(auth) as Record<string, string>

    const backendResponse = await fetch(
      `${modulexServerUrl}/composer/chat/${id}?permanent=${permanent}`,
      {
        method: 'DELETE',
        headers,
      }
    )

    if (!backendResponse.ok) {
      const errorText = await backendResponse.text().catch(() => 'Unknown error')
      return NextResponse.json(
        { message: `Backend error: ${errorText}` },
        { status: backendResponse.status }
      )
    }

    const data = await backendResponse.json()
    return NextResponse.json(data)
  } catch (error) {
    console.error('[Composer Chat Delete Route] Error:', error)
    return NextResponse.json(
      { message: 'Internal server error' },
      { status: 500 }
    )
  }
}

export const dynamic = 'force-dynamic'
export const runtime = 'nodejs'
