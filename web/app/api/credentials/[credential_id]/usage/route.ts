// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { AuthErrors, createBackendHeaders, getAuthContext } from '@/lib/auth/utils'
import { getApiErrorMessage } from '@/lib/utils/api-error'
import { NextRequest, NextResponse } from 'next/server'

// Get credential usage stats
export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ credential_id: string }> }
) {
  try {
    const modulexServerUrl = internalApi()
    if (!modulexServerUrl) {
      return NextResponse.json({ error: 'Backend URL not configured' }, { status: 500 })
    }

    const { searchParams } = new URL(request.url)
    const startDate = searchParams.get('start_date')
    const endDate = searchParams.get('end_date')

    const auth = await getAuthContext(request, { requireOrganization: true, skipUserFetch: true })
    if (!auth || !auth.organizationId) {
      return AuthErrors.MissingOrganization()
    }

    const { credential_id: credentialId } = await params

    const backendUrl = new URL(`${modulexServerUrl}/credentials/${credentialId}/usage`)
    if (startDate) backendUrl.searchParams.set('start_date', startDate)
    if (endDate) backendUrl.searchParams.set('end_date', endDate)

    const headers = createBackendHeaders(auth)
    const response = await fetch(backendUrl.toString(), {
      method: 'GET',
      headers
    })

    if (!response.ok) {
      const message = await getApiErrorMessage(response, 'Failed to fetch credential usage')
      return NextResponse.json({ error: message }, { status: response.status })
    }

    const data = await response.json()
    return NextResponse.json(data)
  } catch (error) {
    console.error('Credential usage API error:', error)
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 })
  }
}
