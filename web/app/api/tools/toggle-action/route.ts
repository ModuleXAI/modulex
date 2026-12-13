// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { getAuthContext, createBackendHeaders, AuthErrors } from '@/lib/auth/utils'
import { NextRequest, NextResponse } from 'next/server'

export async function PUT(request: NextRequest) {
  try {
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

    const { toolName, actionName, isActive } = await request.json()

    const url = `${modulexServerUrl}/auth/tools/${toolName}/actions/${actionName}/status?user_id=${auth.userId || ''}${auth.organizationId ? `&organization_id=${auth.organizationId}` : ''}`
    const headers = createBackendHeaders(auth)

    const response = await fetch(url, {
      method: 'PUT',
      headers,
      body: JSON.stringify({ is_disabled: !isActive })
    })

    if (!response.ok) {
      console.error('Backend error:', response.status, response.statusText)
      return NextResponse.json(
        { error: 'Failed to toggle action status' },
        { status: response.status }
      )
    }

    const result = await response.json()
    return NextResponse.json(result)

  } catch (error) {
    console.error('Action toggle API error:', error)
    return NextResponse.json(
      { error: 'Internal server error' },
      { status: 500 }
    )
  }
}
