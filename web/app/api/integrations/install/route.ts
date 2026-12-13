// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { getAuthContext, createBackendHeaders, AuthErrors } from '@/lib/auth/utils'
import { NextRequest, NextResponse } from 'next/server'

export async function POST(request: NextRequest) {
  try {
    const modulexServerUrl = internalApi()
    if (!modulexServerUrl) {
      return NextResponse.json({ error: 'Backend URL not configured' }, { status: 500 })
    }

    const auth = await getAuthContext(request)
    if (!auth) {
      return AuthErrors.Unauthorized()
    }

    if (!auth.userId) {
      return AuthErrors.Unauthorized()
    }

    const organizationId = auth.organizationId
    const body = await request.json()

    const backendUrl = new URL(`${modulexServerUrl}/integrations/install`)
    backendUrl.searchParams.set('user_id', auth.userId)
    if (organizationId) backendUrl.searchParams.set('organization_id', organizationId)

    const headers = createBackendHeaders(auth)

    const response = await fetch(backendUrl.toString(), {
      method: 'POST',
      headers,
      body: JSON.stringify(body)
    })

    if (!response.ok) {
      const text = await response.text().catch(() => '')
      return NextResponse.json({ error: 'Failed to install tool', detail: text }, { status: response.status })
    }

    const data = await response.json()
    return NextResponse.json(data)
  } catch (error) {
    console.error('Integrations install API error:', error)
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 })
  }
}
