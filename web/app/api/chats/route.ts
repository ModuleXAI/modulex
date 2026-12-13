// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { getAuthContext, createBackendHeaders, AuthErrors } from '@/lib/auth/utils'
import { getApiErrorMessage } from '@/lib/utils/api-error'
import { apiTimer } from '@/lib/utils/api-timing'
import { NextRequest, NextResponse } from 'next/server'

/**
 * GET /api/chats
 * Fetch all chats for the current organization
 * Returns both regular chats and pinned chats from the backend
 */
export async function GET(request: NextRequest) {
  try {
    const timer = apiTimer('GET /api/chats')
    const modulexServerUrl = internalApi()
    if (!modulexServerUrl) {
      return NextResponse.json({ error: 'Backend URL not configured' }, { status: 500 })
    }

    const auth = await getAuthContext(request, { requireOrganization: true, skipUserFetch: true })
    if (!auth || !auth.organizationId) {
      return AuthErrors.MissingOrganization()
    }
    timer.mark('auth')

    const backendUrl = `${modulexServerUrl}/chats`
    const headers = createBackendHeaders(auth)

    const response = await fetch(backendUrl, {
      method: 'GET',
      headers
    })
    timer.mark('backend')

    if (!response.ok) {
      const message = await getApiErrorMessage(response, 'Failed to fetch chats')
      return NextResponse.json({ error: message }, { status: response.status })
    }

    const data = await response.json()
    timer.end()
    return NextResponse.json(data, {
      headers: {
        'Cache-Control': 'private, no-cache, s-maxage=30, stale-while-revalidate=60',
      },
    })
  } catch (error) {
    console.error('Chats GET API error:', error)
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 })
  }
}
