// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { getAuthContext, createBackendHeaders, AuthErrors } from '@/lib/auth/utils'
import { NextRequest, NextResponse } from 'next/server'

export async function GET(request: NextRequest) {
  try {
    const modulexServerUrl = internalApi()?.replace(/\/$/, '')

    if (!modulexServerUrl) {
      return NextResponse.json(
        { success: false, error: 'NEXT_PUBLIC_MODULEX_HOST is not configured' },
        { status: 500 }
      )
    }

    const auth = await getAuthContext(request, { skipUserFetch: true })
    if (!auth) {
      return AuthErrors.Unauthorized()
    }

    const headers = createBackendHeaders(auth)
    const response = await fetch(`${modulexServerUrl}/agents/list`, {
      method: 'GET',
      headers
    })

    if (!response.ok) {
      return NextResponse.json(
        { success: false, error: 'Failed to fetch agents from backend' },
        { status: response.status }
      )
    }

    const data = await response.json()
    return NextResponse.json(data)
  } catch (error) {
    console.error('Error fetching agents:', error)
    return NextResponse.json(
      { success: false, error: 'Internal server error' },
      { status: 500 }
    )
  }
}
