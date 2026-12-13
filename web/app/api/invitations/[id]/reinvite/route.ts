// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { getAuthContext, createBackendHeaders, AuthErrors } from '@/lib/auth/utils'
import { NextResponse } from 'next/server'

export async function POST(request: Request, context: { params: Promise<{ id: string }> }) {
  try {
    const modulexServerUrl = internalApi()
    if (!modulexServerUrl) {
      return NextResponse.json({ error: 'Backend URL not configured' }, { status: 500 })
    }

    const auth = await getAuthContext(request)
    if (!auth) {
      return AuthErrors.Unauthorized()
    }

    const params = await context.params

    const url = new URL(`${modulexServerUrl}/organizations/invitations/${encodeURIComponent(params?.id || '')}/reinvite`)
    if (auth.organizationId) url.searchParams.set('organization_id', auth.organizationId)

    const headers = createBackendHeaders(auth)
    const res = await fetch(url.toString(), {
      method: 'POST',
      headers
    })

    let body: unknown = null
    try {
      body = await res.clone().json()
    } catch {}
    return NextResponse.json(body || {}, { status: res.status })
  } catch (e) {
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 })
  }
}
