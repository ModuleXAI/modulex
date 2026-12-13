// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { getAuthContext, createBackendHeaders } from '@/lib/auth/utils'
import { NextRequest, NextResponse } from 'next/server'

/**
 * POST /api/composer/chat/{id}/revert
 * Revert workflow changes to snapshot state
 */
export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  try {
    const { id } = await params
    const modulexServerUrl = internalApi()
    if (!modulexServerUrl) {
      return NextResponse.json({ message: 'Backend URL not configured' }, { status: 500 })
    }

    const auth = await getAuthContext(request, { requireOrganization: true })
    if (!auth || !auth.organizationId) {
      return NextResponse.json({ message: 'Missing organization' }, { status: 401 })
    }

    const headers = createBackendHeaders(auth) as Record<string, string>

    const backendResponse = await fetch(`${modulexServerUrl}/composer/chat/${id}/revert`, {
      method: 'POST',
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
    console.error('[Composer Revert Route] Error:', error)
    return NextResponse.json(
      { message: 'Internal server error' },
      { status: 500 }
    )
  }
}

export const dynamic = 'force-dynamic'
export const runtime = 'nodejs'
