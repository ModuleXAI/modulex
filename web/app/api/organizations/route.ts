// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { getAuthContext, createBackendHeaders, AuthErrors } from '@/lib/auth/utils'
import { getApiErrorMessage } from '@/lib/utils/api-error'
import { NextRequest, NextResponse } from 'next/server'

// Create a new organization
export async function POST(request: NextRequest) {
  try {
    const modulexServerUrl = internalApi()
    if (!modulexServerUrl) {
      return NextResponse.json({ error: 'Backend URL not configured' }, { status: 500 })
    }

    const auth = await getAuthContext(request)
    if (!auth) {
      return AuthErrors.Unauthorized()
    }

    const body = await request.json().catch(() => ({})) as {
      name?: string
    }

    if (!body.name || typeof body.name !== 'string') {
      return NextResponse.json({ error: 'Organization name is required' }, { status: 400 })
    }

    if (body.name.length > 40) {
      return NextResponse.json({ error: 'Organization name must be 40 characters or less' }, { status: 400 })
    }

    const headers = createBackendHeaders(auth)

    const response = await fetch(`${modulexServerUrl}/organizations`, {
      method: 'POST',
      headers,
      body: JSON.stringify({ name: body.name }),
    })

    const data = await response.json().catch(() => ({}))

    if (!response.ok) {
      // Pass through the error structure for specific error handling
      return NextResponse.json(data, { status: response.status })
    }

    return NextResponse.json(data)
  } catch (error) {
    console.error('Organization creation API error:', error)
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 })
  }
}
