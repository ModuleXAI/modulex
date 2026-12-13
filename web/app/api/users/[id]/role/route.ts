// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { getAuthContext, createBackendHeaders, AuthErrors } from '@/lib/auth/utils'
import { NextResponse } from 'next/server'

export async function PUT(request: Request, context: { params: Promise<{ id: string }> }) {
  try {
    const modulexServerUrl = internalApi()
    if (!modulexServerUrl) {
      return NextResponse.json({ error: 'Backend URL not configured' }, { status: 500 })
    }

    const auth = await getAuthContext(request, { requireOrganization: true })
    if (!auth || !auth.organizationId) {
      return AuthErrors.MissingOrganization()
    }

    const params = await context.params
    const body = await request.json().catch(() => ({})) as { role?: 'admin' }
    const role = body.role
    if (role !== 'admin') {
      return NextResponse.json({ error: 'role must be admin' }, { status: 400 })
    }

    const url = `${modulexServerUrl}/organizations/${encodeURIComponent(auth.organizationId)}/users/${encodeURIComponent(params?.id || '')}/role`
    const headers = createBackendHeaders(auth)
    const res = await fetch(url, {
      method: 'PUT',
      headers,
      body: JSON.stringify({ role })
    })

    let data: unknown = null
    try { data = await res.clone().json() } catch {}
    return NextResponse.json(data || {}, { status: res.status })
  } catch (e) {
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 })
  }
}
