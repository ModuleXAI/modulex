// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { getAuthContext, createBackendHeaders, AuthErrors } from '@/lib/auth/utils'
import { NextRequest, NextResponse } from 'next/server'

export async function GET(request: NextRequest) {
  try {
    // Query parameter'dan toolName'i al
    const { searchParams } = new URL(request.url)
    const toolName = searchParams.get('toolName')

    if (!toolName) {
      return NextResponse.json(
        { error: 'Tool name is required as query parameter' },
        { status: 400 }
      )
    }

    const modulexServerUrl = internalApi()
    if (!modulexServerUrl) {
      return NextResponse.json(
        { error: 'Backend URL not configured' },
        { status: 500 }
      )
    }

    const auth = await getAuthContext(request)
    if (!auth) {
      return AuthErrors.Unauthorized()
    }

    if (!auth.userId) {
      return AuthErrors.Unauthorized()
    }

    const organizationId = auth.organizationId
    const headers = createBackendHeaders(auth)

    // Backend'den auth URL'ini al
    const response = await fetch(`${modulexServerUrl}/auth/url/${toolName}?user_id=${auth.userId}${organizationId ? `&organization_id=${organizationId}` : ''}`, {
      method: 'GET',
      headers
    })

    if (!response.ok) {
      console.error('Backend auth URL failed:', response.status, response.statusText)
      return NextResponse.json(
        { error: 'Failed to get auth URL from backend' },
        { status: response.status }
      )
    }

    const authData = await response.json()


    return NextResponse.json(authData)

  } catch (error) {
    console.error('Auth URL API error:', error)
    return NextResponse.json(
      { error: 'Internal server error' },
      { status: 500 }
    )
  }
}
