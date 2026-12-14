// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { getAuthContext, createBackendHeaders, AuthErrors } from '@/lib/auth/utils'
import { getApiErrorMessage } from '@/lib/utils/api-error'
import { apiTimer } from '@/lib/utils/api-timing'
import { NextRequest, NextResponse } from 'next/server'

// Get knowledge bases list
export async function GET(request: NextRequest) {
  try {
    const timer = apiTimer('GET /api/knowledge-bases')
    const modulexServerUrl = internalApi()
    if (!modulexServerUrl) {
      return NextResponse.json({ error: 'Backend URL not configured' }, { status: 500 })
    }

    const auth = await getAuthContext(request, { requireOrganization: true, skipUserFetch: true })
    if (!auth || !auth.organizationId) {
      return AuthErrors.MissingOrganization()
    }
    timer.mark('auth')

    const { searchParams } = new URL(request.url)
    const page = searchParams.get('page')
    const pageSize = searchParams.get('page_size')

    const backendUrl = new URL(`${modulexServerUrl}/knowledge-bases`)
    if (page) backendUrl.searchParams.set('page', page)
    if (pageSize) backendUrl.searchParams.set('page_size', pageSize)

    const headers = createBackendHeaders(auth)
    const response = await fetch(backendUrl.toString(), {
      method: 'GET',
      headers
    })
    timer.mark('backend')

    if (!response.ok) {
      const message = await getApiErrorMessage(response, 'Failed to fetch knowledge bases')
      return NextResponse.json({ error: message }, { status: response.status })
    }

    const data = await response.json()

    // Backend returns array directly, wrap it in expected format
    const result = Array.isArray(data)
      ? { items: data, total: data.length, page: 1, page_size: data.length }
      : data

    timer.end()
    return NextResponse.json(result, {
      headers: {
        // App cache owns freshness; no HTTP SWR layer that could mask a KB write.
        'Cache-Control': 'private, no-store',
      },
    })
  } catch (error) {
    console.error('Knowledge bases GET API error:', error)
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 })
  }
}

// Create new knowledge base
export async function POST(request: NextRequest) {
  try {
    const modulexServerUrl = internalApi()
    if (!modulexServerUrl) {
      return NextResponse.json({ error: 'Backend URL not configured' }, { status: 500 })
    }

    const auth = await getAuthContext(request, { requireOrganization: true })
    if (!auth || !auth.organizationId) {
      return AuthErrors.MissingOrganization()
    }

    const body = await request.json()

    const headers = createBackendHeaders(auth)
    const response = await fetch(`${modulexServerUrl}/knowledge-bases`, {
      method: 'POST',
      headers,
      body: JSON.stringify(body)
    })

    if (!response.ok) {
      // Pass the structured body through (not a flattened string) so a workspace
      // quota denial keeps its {code, layer, current, limit, reason} envelope.
      const text = await response.text().catch(() => '')
      try {
        const json = text ? JSON.parse(text) : { error: 'Failed to create knowledge base' }
        return NextResponse.json(json, { status: response.status })
      } catch {
        return NextResponse.json(
          { error: text || 'Failed to create knowledge base' },
          { status: response.status }
        )
      }
    }

    const data = await response.json()
    return NextResponse.json(data)
  } catch (error) {
    console.error('Knowledge bases POST API error:', error)
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 })
  }
}
