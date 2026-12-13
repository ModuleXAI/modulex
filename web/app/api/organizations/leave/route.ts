// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { NextRequest, NextResponse } from 'next/server'
import { getAuthContext, createBackendHeaders, AuthErrors } from '@/lib/auth/utils'

export async function POST(req: NextRequest) {
  try {
    // Use standardized auth context
    const auth = await getAuthContext(req, { requireOrganization: true })

    if (!auth) {
      return AuthErrors.Unauthorized()
    }

    if (!auth.organizationId) {
      return AuthErrors.MissingOrganization()
    }

    const modulexServerUrl = internalApi()
    if (!modulexServerUrl) {
      return NextResponse.json(
        { error: 'Backend URL not configured' },
        { status: 500 }
      )
    }

    // Use standardized headers
    const headers = createBackendHeaders(auth)

    const response = await fetch(
      `${modulexServerUrl}/auth/organizations/leave`,
      {
        method: 'POST',
        headers
      }
    )

    const data = await response.json()

    if (!response.ok) {
      return NextResponse.json(
        { error: data.detail || 'Failed to leave organization' },
        { status: response.status }
      )
    }

    return NextResponse.json(data)
  } catch (error) {
    console.error('Error leaving organization:', error)
    return NextResponse.json(
      { error: 'Internal server error' },
      { status: 500 }
    )
  }
}
