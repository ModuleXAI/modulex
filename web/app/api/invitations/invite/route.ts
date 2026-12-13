// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { getAuthContext, createBackendHeaders, AuthErrors } from '@/lib/auth/utils'
import { NextRequest, NextResponse } from 'next/server'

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
      invited_email?: string
      role?: 'admin'
      invitation_message?: string
    }

    const url = new URL(`${modulexServerUrl}/organizations/invite`)
    if (auth.organizationId) url.searchParams.set('organization_id', auth.organizationId)

    const headers = createBackendHeaders(auth)
    const res = await fetch(url.toString(), {
      method: 'POST',
      headers,
      body: JSON.stringify(body)
    })

    let data: unknown = null
    try {
      data = await res.clone().json()
    } catch {}

    return NextResponse.json(data || {}, { status: res.status })
  } catch (e) {
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 })
  }
}
