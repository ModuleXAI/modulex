// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { getAuthContext, createBackendHeaders, AuthErrors } from '@/lib/auth/utils'
import { getApiErrorMessage } from '@/lib/utils/api-error'
import { apiTimer } from '@/lib/utils/api-timing'
import { NextRequest, NextResponse } from 'next/server'

// Browse all integrations with filtering
export async function GET(request: NextRequest) {
  try {
    const timer = apiTimer('GET /api/integrations/browse')
    const modulexServerUrl = internalApi()
    if (!modulexServerUrl) {
      return NextResponse.json({ error: 'Backend URL not configured' }, { status: 500 })
    }

    const { searchParams } = new URL(request.url)
    const category = searchParams.get('category')
    const type = searchParams.get('type')
    const search = searchParams.get('search')
    const page = searchParams.get('page')
    const pageSize = searchParams.get('page_size')
    const authType = searchParams.get('auth_type')
    const includeDetails = searchParams.get('include_details')
    const paginate = searchParams.get('paginate')

    // Skip slow currentUser() call - browse doesn't need userId
    const auth = await getAuthContext(request, { skipUserFetch: true })
    if (!auth) {
      return AuthErrors.Unauthorized()
    }
    timer.mark('auth')

    const backendUrl = new URL(`${modulexServerUrl}/integrations/browse`)
    if (category) backendUrl.searchParams.set('category', category)
    if (type) backendUrl.searchParams.set('type', type)
    if (search) backendUrl.searchParams.set('search', search)
    if (page) backendUrl.searchParams.set('page', page)
    if (pageSize) backendUrl.searchParams.set('page_size', pageSize)
    if (authType) backendUrl.searchParams.set('auth_type', authType)
    if (includeDetails) backendUrl.searchParams.set('include_details', includeDetails)
    if (paginate) backendUrl.searchParams.set('paginate', paginate)

    const headers = createBackendHeaders(auth)

    const response = await fetch(backendUrl.toString(), {
      method: 'GET',
      headers
    })
    timer.mark('backend')

    if (!response.ok) {
      const message = await getApiErrorMessage(response, 'Failed to browse integrations')
      return NextResponse.json({ error: message }, { status: response.status })
    }

    const data = await response.json()
    timer.end()
    return NextResponse.json(data, {
      headers: {
        // Per-org authed data: never shared-cacheable (would risk cross-tenant
        // serving) and never HTTP-cached under the app-level cache (would mask a
        // post-mutation refetch). The app owns freshness.
        'Cache-Control': 'private, no-store',
      },
    })
  } catch (error) {
    console.error('Integrations browse API error:', error)
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 })
  }
}
