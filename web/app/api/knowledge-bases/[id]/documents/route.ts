// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { getAuthContext, createBackendHeaders, AuthErrors } from '@/lib/auth/utils'
import { getApiErrorMessage } from '@/lib/utils/api-error'
import { NextRequest, NextResponse } from 'next/server'

// List documents in a knowledge base
export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> }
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

    const { id } = await params

    const headers = createBackendHeaders(auth)
    const response = await fetch(`${modulexServerUrl}/knowledge-bases/${id}/documents`, {
      method: 'GET',
      headers
    })

    if (!response.ok) {
      const message = await getApiErrorMessage(response, 'Failed to fetch documents')
      return NextResponse.json({ error: message }, { status: response.status })
    }

    const data = await response.json()

    // Backend returns array directly, wrap it in expected format
    const documents = Array.isArray(data) ? data : (data.items || [])
    return NextResponse.json({
      items: documents,
      total: documents.length
    })
  } catch (error) {
    console.error('Documents GET API error:', error)
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 })
  }
}

// Upload document to a knowledge base
export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> }
) {
  try {
    const modulexServerUrl = internalApi()
    if (!modulexServerUrl) {
      return NextResponse.json({ error: 'Backend URL not configured' }, { status: 500 })
    }

    const auth = await getAuthContext(request, { requireOrganization: true })
    if (!auth || !auth.organizationId) {
      return AuthErrors.MissingOrganization()
    }

    const { id } = await params

    // Forward the multipart form data directly
    const formData = await request.formData()

    // Create headers without Content-Type (let fetch set it for multipart)
    const headers: Record<string, string> = {
      'Authorization': `Bearer ${auth.token}`,
      'X-Organization-ID': auth.organizationId,
    }
    if (auth.userId) {
      headers['X-User-ID'] = auth.userId
    }

    const response = await fetch(`${modulexServerUrl}/knowledge-bases/${id}/documents`, {
      method: 'POST',
      headers,
      body: formData
    })

    if (!response.ok) {
      const message = await getApiErrorMessage(response, 'Failed to upload document')
      return NextResponse.json({ error: message }, { status: response.status })
    }

    const data = await response.json()
    return NextResponse.json(data)
  } catch (error) {
    console.error('Document upload POST API error:', error)
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 })
  }
}
