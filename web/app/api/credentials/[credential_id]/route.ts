// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { getAuthContext, createBackendHeaders, AuthErrors } from '@/lib/auth/utils'
import { getApiErrorMessage } from '@/lib/utils/api-error'
import { NextRequest, NextResponse } from 'next/server'

// Get single credential
export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ credential_id: string }> }
) {
  try {
    const modulexServerUrl = internalApi()
    if (!modulexServerUrl) {
      return NextResponse.json({ error: 'Backend URL not configured' }, { status: 500 })
    }

    const auth = await getAuthContext(request, { requireOrganization: true, skipUserFetch: true })
    if (!auth || !auth.organizationId) {
      return AuthErrors.MissingOrganization()
    }

    const { searchParams } = new URL(request.url)
    const includeMasked = searchParams.get('include_masked')

    const { credential_id: credentialId } = await params

    const backendUrl = new URL(`${modulexServerUrl}/credentials/${credentialId}`)
    if (includeMasked) backendUrl.searchParams.set('include_masked', includeMasked)

    const headers = createBackendHeaders(auth)
    const response = await fetch(backendUrl.toString(), {
      method: 'GET',
      headers
    })

    if (!response.ok) {
      const message = await getApiErrorMessage(response, 'Failed to fetch credential')
      return NextResponse.json({ error: message }, { status: response.status })
    }

    const data = await response.json()
    return NextResponse.json(data)
  } catch (error) {
    console.error('Credential GET API error:', error)
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 })
  }
}

// Update credential
export async function PUT(
  request: NextRequest,
  { params }: { params: Promise<{ credential_id: string }> }
) {
  try {
    const modulexServerUrl = internalApi()
    if (!modulexServerUrl) {
      return NextResponse.json({ error: 'Backend URL not configured' }, { status: 500 })
    }

    const auth = await getAuthContext(request, { requireOrganization: true })
    if (!auth || !auth.organizationId) {
      return AuthErrors.MissingOrganization()
    }

    const { credential_id: credentialId } = await params
    const body = await request.json()

    const headers = createBackendHeaders(auth)
    const response = await fetch(`${modulexServerUrl}/credentials/${credentialId}`, {
      method: 'PUT',
      headers,
      body: JSON.stringify(body)
    })

    if (!response.ok) {
      const message = await getApiErrorMessage(response, 'Failed to update credential')
      return NextResponse.json({ error: message }, { status: response.status })
    }

    const data = await response.json()
    return NextResponse.json(data)
  } catch (error) {
    console.error('Credential PUT API error:', error)
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 })
  }
}

// Delete credential
export async function DELETE(
  request: NextRequest,
  { params }: { params: Promise<{ credential_id: string }> }
) {
  try {
    const modulexServerUrl = internalApi()
    if (!modulexServerUrl) {
      return NextResponse.json({ error: 'Backend URL not configured' }, { status: 500 })
    }

    const auth = await getAuthContext(request, { requireOrganization: true })
    if (!auth || !auth.organizationId) {
      return AuthErrors.MissingOrganization()
    }

    const { searchParams } = new URL(request.url)
    const hardDelete = searchParams.get('hard_delete')

    const { credential_id: credentialId } = await params

    const backendUrl = new URL(`${modulexServerUrl}/credentials/${credentialId}`)
    if (hardDelete) backendUrl.searchParams.set('hard_delete', hardDelete)

    const headers = createBackendHeaders(auth)
    const response = await fetch(backendUrl.toString(), {
      method: 'DELETE',
      headers
    })

    if (!response.ok) {
      const message = await getApiErrorMessage(response, 'Failed to delete credential')
      return NextResponse.json({ error: message }, { status: response.status })
    }

    return new NextResponse(null, { status: 204 })
  } catch (error) {
    console.error('Credential DELETE API error:', error)
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 })
  }
}
