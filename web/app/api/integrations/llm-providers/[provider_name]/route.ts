// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { getAuthContext, createBackendHeaders, AuthErrors } from '@/lib/auth/utils'
import { getApiErrorMessage } from '@/lib/utils/api-error'
import { NextRequest, NextResponse } from 'next/server'

// Get detailed information for a specific LLM provider
export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ provider_name: string }> }
) {
  try {
    const modulexServerUrl = internalApi()
    if (!modulexServerUrl) {
      return NextResponse.json({ error: 'Backend URL not configured' }, { status: 500 })
    }

    const { provider_name } = await params
    const auth = await getAuthContext(request, { skipUserFetch: true })
    if (!auth) {
      return AuthErrors.Unauthorized()
    }

    const headers = createBackendHeaders(auth)

    const response = await fetch(`${modulexServerUrl}/integrations/llm-providers/${provider_name}`, {
      method: 'GET',
      headers
    })

    if (!response.ok) {
      const message = await getApiErrorMessage(response, `Failed to fetch LLM provider details for ${provider_name}`)
      return NextResponse.json({ error: message }, { status: response.status })
    }

    const data = await response.json()
    return NextResponse.json(data, {
      headers: {
        // Per-org authed data: not shared-cacheable, not HTTP-cached under the
        // app cache (see integrations/browse route for rationale).
        'Cache-Control': 'private, no-store',
      },
    })
  } catch (error) {
    console.error('LLM provider detail API error:', error)
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 })
  }
}
