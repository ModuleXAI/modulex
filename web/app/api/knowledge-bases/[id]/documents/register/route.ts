// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { getAuthContext, createBackendHeaders, AuthErrors } from '@/lib/auth/utils'
import { NextRequest, NextResponse } from 'next/server'

// Finalize a direct-uploaded object as a knowledge-base document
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
    const body = await request.json()

    const headers = createBackendHeaders(auth)
    const response = await fetch(`${modulexServerUrl}/knowledge-bases/${id}/documents/register`, {
      method: 'POST',
      headers,
      body: JSON.stringify(body)
    })

    if (!response.ok) {
      // Pass the structured body through (not a flattened string) so a workspace
      // quota denial keeps its {code, layer, current, limit, reason} envelope.
      const text = await response.text().catch(() => '')
      try {
        const json = text ? JSON.parse(text) : { error: 'Failed to register document' }
        return NextResponse.json(json, { status: response.status })
      } catch {
        return NextResponse.json(
          { error: text || 'Failed to register document' },
          { status: response.status }
        )
      }
    }

    const data = await response.json()
    return NextResponse.json(data)
  } catch (error) {
    console.error('Document register POST API error:', error)
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 })
  }
}
