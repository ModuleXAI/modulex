// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { getAuthContext, createBackendHeaders, AuthErrors } from '@/lib/auth/utils'
import { getApiErrorMessage } from '@/lib/utils/api-error'
import { NextRequest, NextResponse } from 'next/server'

// Get organization knowledge base statistics
export async function GET(request: NextRequest) {
  try {
    const modulexServerUrl = internalApi()
    if (!modulexServerUrl) {
      return NextResponse.json({ error: 'Backend URL not configured' }, { status: 500 })
    }

    const auth = await getAuthContext(request, { requireOrganization: true, skipUserFetch: true })
    if (!auth || !auth.organizationId) {
      return AuthErrors.MissingOrganization()
    }

    const headers = createBackendHeaders(auth)
    const response = await fetch(`${modulexServerUrl}/knowledge-bases/stats`, {
      method: 'GET',
      headers
    })

    if (!response.ok) {
      const message = await getApiErrorMessage(response, 'Failed to fetch knowledge base stats')
      return NextResponse.json({ error: message }, { status: response.status })
    }

    const data = await response.json()
    return NextResponse.json(data)
  } catch (error) {
    console.error('Knowledge bases stats GET API error:', error)
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 })
  }
}
