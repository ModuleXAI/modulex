// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { NextRequest, NextResponse } from 'next/server'
import { getAuthContext, createBackendHeaders, AuthErrors } from '@/lib/auth/utils'
import { getApiErrorMessage } from '@/lib/utils/api-error'

// GET /api/organizations/settings → backend GET /organizations/settings
// Returns { llm_model_visibility, composer_llm }. Any member may read.
export async function GET(req: NextRequest) {
  try {
    const auth = await getAuthContext(req, { requireOrganization: true, skipUserFetch: true })
    if (!auth) return AuthErrors.Unauthorized()
    if (!auth.organizationId) return AuthErrors.MissingOrganization()

    const modulexServerUrl = internalApi()
    if (!modulexServerUrl) {
      return NextResponse.json({ error: 'Backend URL not configured' }, { status: 500 })
    }

    const response = await fetch(`${modulexServerUrl}/organizations/settings`, {
      method: 'GET',
      headers: createBackendHeaders(auth),
    })

    if (!response.ok) {
      const message = await getApiErrorMessage(response, 'Failed to fetch organization settings')
      return NextResponse.json({ error: message }, { status: response.status })
    }

    return NextResponse.json(await response.json())
  } catch (error) {
    console.error('Organization settings GET error:', error)
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 })
  }
}
