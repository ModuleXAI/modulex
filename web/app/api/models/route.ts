// Modified for the self-hosted version of ModuleX.
import { NextResponse } from 'next/server'
import { internalApi } from '@/lib/backend'
import { AuthErrors, createBackendHeaders, getAuthContext } from '@/lib/auth/utils'
import { modelsWithStatus } from '@/lib/config/models'

export async function GET(request: Request) {
  const headers = { 'Cache-Control': 'private, no-store' }
  try {
    const auth = await getAuthContext(request, { skipUserFetch: true })
    if (!auth) return AuthErrors.Unauthorized()
    if (!auth.organizationId) return AuthErrors.MissingOrganization()

    const catalog = await fetch(`${internalApi()}/organizations/llms`, {
      headers: createBackendHeaders(auth), cache: 'no-store', redirect: 'error',
    })
    if (catalog.status === 401) return AuthErrors.Unauthorized()
    if (catalog.status === 403) return AuthErrors.Forbidden()
    if (!catalog.ok) throw new Error('Catalog unavailable')
    const { all, active, inactive } = modelsWithStatus(await catalog.json())
    return NextResponse.json({ success: true, models: all, active, inactive }, { headers })
  } catch {
    return NextResponse.json({ success: false, error: 'Unable to load workspace models' },
      { status: 502, headers })
  }
}
