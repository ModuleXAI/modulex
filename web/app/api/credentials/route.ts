// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { getAuthContext, createBackendHeaders, AuthErrors } from '@/lib/auth/utils'
import { getApiErrorMessage } from '@/lib/utils/api-error'
import { apiTimer } from '@/lib/utils/api-timing'
import { NextRequest, NextResponse } from 'next/server'

// Get credentials list
export async function GET(request: NextRequest) {
  try {
    const timer = apiTimer('GET /api/credentials')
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
    const integrationName = searchParams.get('integration_name')
    const authType = searchParams.get('auth_type')
    const isActive = searchParams.get('is_active')
    const limit = searchParams.get('limit')
    const offset = searchParams.get('offset')

    const backendUrl = new URL(`${modulexServerUrl}/credentials`)
    if (integrationName) backendUrl.searchParams.set('integration_name', integrationName)
    if (authType) backendUrl.searchParams.set('auth_type', authType)
    if (isActive) backendUrl.searchParams.set('is_active', isActive)
    if (limit) backendUrl.searchParams.set('limit', limit)
    if (offset) backendUrl.searchParams.set('offset', offset)

    const headers = createBackendHeaders(auth)
    const response = await fetch(backendUrl.toString(), {
      method: 'GET',
      headers
    })
    timer.mark('backend')

    if (!response.ok) {
      const message = await getApiErrorMessage(response, 'Failed to fetch credentials')
      return NextResponse.json({ error: message }, { status: response.status })
    }

    const data = await response.json()
    timer.end()
    return NextResponse.json(data)
  } catch (error) {
    console.error('Credentials GET API error:', error)
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 })
  }
}

// Create new credential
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
    const response = await fetch(`${modulexServerUrl}/credentials`, {
      method: 'POST',
      headers,
      body: JSON.stringify(body)
    })

    if (!response.ok) {
      const message = await getApiErrorMessage(response, 'Failed to create credential')
      return NextResponse.json({ error: message }, { status: response.status })
    }

    const data = await response.json()
    return NextResponse.json(data)
  } catch (error) {
    console.error('Credentials POST API error:', error)
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 })
  }
}
