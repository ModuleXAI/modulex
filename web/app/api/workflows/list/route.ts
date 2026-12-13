// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { getAuthContext, createBackendHeaders, AuthErrors } from '@/lib/auth/utils'
import { apiTimer } from '@/lib/utils/api-timing'
import { cookies } from 'next/headers'

export const maxDuration = 30
export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET(req: Request) {
  try {
    const timer = apiTimer('GET /api/workflows/list')
    const modulexServerUrl = internalApi()?.replace(/\/$/, '')
    if (!modulexServerUrl) {
      return new Response('Server not configured', { status: 500 })
    }

    const auth = await getAuthContext(req, { skipUserFetch: true })
    if (!auth) {
      return AuthErrors.Unauthorized()
    }
    timer.mark('auth')

    const cookieStore = await cookies()
    const cookieOrgId = cookieStore.get('selected_organization_id')?.value || null

    const organizationId = cookieOrgId || auth.organizationId || undefined
    const baseHeaders = createBackendHeaders(auth) as Record<string, string>
    const headers: Record<string, string> = {
      ...baseHeaders,
      'Content-Type': 'application/json',
      ...(organizationId ? { 'X-Organization-ID': organizationId } : {}),
    }

    const response = await fetch(`${modulexServerUrl}/workflows`, {
      method: 'GET',
      headers,
    })
    timer.mark('backend')

    if (!response.ok) {
      const errorText = await response.text().catch(() => 'Unknown error')
      console.error('[workflows/list] Failed to fetch workflows:', errorText)
      return new Response(`Failed to fetch workflows: ${errorText}`, { status: response.status })
    }

    const data = await response.json()
    timer.end()

    return new Response(JSON.stringify(data), {
      status: 200,
      headers: {
        'Content-Type': 'application/json',
        // App-level cache (workflow-sync store / socket) owns freshness; no HTTP
        // SWR layer that could mask a create/rename/delete.
        'Cache-Control': 'private, no-store',
      },
    })
  } catch (error) {
    console.error('[workflows/list] error:', error)
    return new Response('Error fetching workflows', {
      status: 500,
      statusText: 'Internal Server Error',
    })
  }
}
