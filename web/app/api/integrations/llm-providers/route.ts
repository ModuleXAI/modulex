// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { getAuthContext, createBackendHeaders, AuthErrors } from '@/lib/auth/utils'
import { getApiErrorMessage } from '@/lib/utils/api-error'
import { NextRequest, NextResponse } from 'next/server'

// Get only LLM provider integrations
export async function GET(request: NextRequest) {
  try {
    const modulexServerUrl = internalApi()
    if (!modulexServerUrl) {
      return NextResponse.json({ error: 'Backend URL not configured' }, { status: 500 })
    }

    // Skip slow currentUser() call - list doesn't need userId
    const auth = await getAuthContext(request, { skipUserFetch: true })
    if (!auth) {
      return AuthErrors.Unauthorized()
    }

    const headers = createBackendHeaders(auth)

    const response = await fetch(`${modulexServerUrl}/integrations/llm-providers`, {
      method: 'GET',
      headers
    })

    if (!response.ok) {
      const message = await getApiErrorMessage(response, 'Failed to fetch LLM providers')
      return NextResponse.json({ error: message }, { status: response.status })
    }

    const data = await response.json()
    return NextResponse.json(data)
  } catch (error) {
    console.error('Integrations LLM providers API error:', error)
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 })
  }
}
