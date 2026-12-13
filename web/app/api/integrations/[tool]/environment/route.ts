// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { getAuthContext, createBackendHeaders, AuthErrors } from '@/lib/auth/utils'
import { NextResponse } from 'next/server'

export async function PUT(request: Request, context: { params: Promise<{ tool: string }> }) {
  try {
    const modulexServerUrl = internalApi()
    if (!modulexServerUrl) {
      return NextResponse.json({ error: 'Backend URL not configured' }, { status: 500 })
    }

    const params = await context.params
    const body = await request.json()
    const toolName = params?.tool

    const backendUrl = new URL(`${modulexServerUrl}/integrations/${toolName}/environment`)
    const auth = await getAuthContext(request)
    if (!auth) {
      return AuthErrors.Unauthorized()
    }

    if (auth.organizationId) {
      backendUrl.searchParams.set('organization_id', auth.organizationId)
    }

    const headers = createBackendHeaders(auth)

    const response = await fetch(backendUrl.toString(), {
      method: 'PUT',
      headers,
      body: JSON.stringify(body)
    })

    if (!response.ok) {
      const text = await response.text().catch(() => '')
      return NextResponse.json({ error: 'Failed to update environment variables', detail: text }, { status: response.status })
    }

    const data = await response.json().catch(() => ({}))
    return NextResponse.json(data)
  } catch (error) {
    console.error('Integrations environment update API error:', error)
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 })
  }
}
