// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { getAuthContext, createBackendHeaders, AuthErrors } from '@/lib/auth/utils'
import { getApiErrorMessage } from '@/lib/utils/api-error'
import { apiTimer } from '@/lib/utils/api-timing'
import { NextRequest, NextResponse } from 'next/server'

export async function GET(request: NextRequest) {
  try {
    const timer = apiTimer('GET /api/analytics/tools')
    const modulexServerUrl = internalApi()
    if (!modulexServerUrl) {
      return NextResponse.json({ error: 'Backend URL not configured' }, { status: 500 })
    }

    const auth = await getAuthContext(request, { skipUserFetch: true })
    if (!auth) {
      return AuthErrors.Unauthorized()
    }
    timer.mark('auth')

    const { searchParams } = new URL(request.url)
    const period = searchParams.get('period') || '24h'

    const backendUrl = new URL(`${modulexServerUrl}/dashboard/analytics/tools`)
    backendUrl.searchParams.set('period', period)
    if (auth.organizationId) backendUrl.searchParams.set('organization_id', auth.organizationId)

    const headers = createBackendHeaders(auth)
    const response = await fetch(backendUrl.toString(), {
      method: 'GET',
      headers
    })
    timer.mark('backend')

    if (!response.ok) {
      const message = await getApiErrorMessage(response, 'Failed to load analytics tools')
      return NextResponse.json({ error: message }, { status: response.status })
    }
    const data = await response.json()
    timer.end()
    return NextResponse.json(data)
  } catch (error) {
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 })
  }
}
