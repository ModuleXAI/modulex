// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { getAuthContext, createBackendHeaders, AuthErrors } from '@/lib/auth/utils'
import { NextRequest, NextResponse } from 'next/server'

export async function DELETE(request: NextRequest) {
  try {
    const auth = await getAuthContext(request)
    if (!auth) {
      return AuthErrors.Unauthorized()
    }

    if (!auth.userId) {
      return AuthErrors.Unauthorized()
    }

    const { toolName } = await request.json()

    if (!toolName) {
      return NextResponse.json(
        { error: 'Tool name is required' },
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

    const organizationId = auth.organizationId
    const headers = createBackendHeaders(auth)

    // Backend'e disconnect isteği gönder
    const response = await fetch(`${modulexServerUrl}/auth/tools/${toolName}?user_id=${auth.userId}${organizationId ? `&organization_id=${organizationId}` : ''}`, {
      method: 'DELETE',
      headers
    })

    if (!response.ok) {
      console.error('Backend disconnect failed:', response.status, response.statusText)
      return NextResponse.json(
        { error: 'Failed to disconnect tool from backend' },
        { status: response.status }
      )
    }

    return NextResponse.json({
      success: true,
      message: `Tool ${toolName} disconnected successfully`
    })

  } catch (error) {
    console.error('Disconnect API error:', error)
    return NextResponse.json(
      { error: 'Internal server error' },
      { status: 500 }
    )
  }
}
