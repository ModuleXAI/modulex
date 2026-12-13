// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { getAuthContext, createBackendHeaders, AuthErrors } from '@/lib/auth/utils'
import { getApiErrorMessage } from '@/lib/utils/api-error'
import { NextRequest, NextResponse } from 'next/server'

// Test credential
export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ credential_id: string }> }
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

    const { credential_id: credentialId } = await params

    const headers = createBackendHeaders(auth)
    const response = await fetch(`${modulexServerUrl}/credentials/${credentialId}/test`, {
      method: 'POST',
      headers
    })

    if (!response.ok) {
      const message = await getApiErrorMessage(response, 'Failed to test credential')
      return NextResponse.json({ error: message }, { status: response.status })
    }

    const data = await response.json()
    return NextResponse.json(data)
  } catch (error) {
    console.error('Credential test API error:', error)
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 })
  }
}
