// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { getAuthContext, createBackendHeaders, AuthErrors } from '@/lib/auth/utils'
import { getApiErrorMessage } from '@/lib/utils/api-error'
import { NextRequest, NextResponse } from 'next/server'

// Get document chunks
export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ id: string; docId: string }> }
) {
  try {
    const modulexServerUrl = internalApi()
    if (!modulexServerUrl) {
      return NextResponse.json({ error: 'Backend URL not configured' }, { status: 500 })
    }

    const auth = await getAuthContext(request, { requireOrganization: true, skipUserFetch: true })
    if (!auth || !auth.organizationId) {
      return AuthErrors.MissingOrganization()
    }

    const { id, docId } = await params
    const { searchParams } = new URL(request.url)
    const limit = searchParams.get('limit')
    const offset = searchParams.get('offset')

    const backendUrl = new URL(`${modulexServerUrl}/knowledge-bases/${id}/documents/${docId}/chunks`)
    if (limit) backendUrl.searchParams.set('limit', limit)
    if (offset) backendUrl.searchParams.set('offset', offset)

    const headers = createBackendHeaders(auth)
    const response = await fetch(backendUrl.toString(), {
      method: 'GET',
      headers
    })

    if (!response.ok) {
      const message = await getApiErrorMessage(response, 'Failed to fetch document chunks')
      return NextResponse.json({ error: message }, { status: response.status })
    }

    const data = await response.json()
    return NextResponse.json(data)
  } catch (error) {
    console.error('Document chunks GET API error:', error)
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 })
  }
}
