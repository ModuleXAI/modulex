// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { getAuthContext, createBackendHeaders, AuthErrors } from '@/lib/auth/utils'
import { NextRequest, NextResponse } from 'next/server'

export async function GET(request: NextRequest) {
  try {
    const modulexServerUrl = internalApi()
    if (!modulexServerUrl) {
      return NextResponse.json({ error: 'Backend URL not configured' }, { status: 500 })
    }

    // Skip slow currentUser() call - list doesn't need userId
    const auth = await getAuthContext(request, { skipUserFetch: true })
    if (!auth) {
      return AuthErrors.Unauthorized()
    }

    const organizationId = auth.organizationId

    const backendUrl = new URL(`${modulexServerUrl}/integrations/installed`)
    if (organizationId) backendUrl.searchParams.set('organization_id', organizationId)

    const headers = createBackendHeaders(auth)

    const response = await fetch(backendUrl.toString(), {
      method: 'GET',
      headers
    })

    if (!response.ok) {
      const text = await response.text().catch(() => '')
      return NextResponse.json({ error: 'Failed to fetch installed tools', detail: text }, { status: response.status })
    }

    const data = await response.json()
    return NextResponse.json(data)
  } catch (error) {
    console.error('Integrations installed API error:', error)
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 })
  }
}
