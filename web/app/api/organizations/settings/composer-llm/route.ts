// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { NextRequest, NextResponse } from 'next/server'
import { getAuthContext, createBackendHeaders, AuthErrors } from '@/lib/auth/utils'
import { getApiErrorMessage } from '@/lib/utils/api-error'

// PUT /api/organizations/settings/composer-llm → backend PUT same path.
// Body: { integration_name, provider_id, model_id, credential_id? }. Admin/owner only
// (the backend enforces the role; FE gates the UI). Sets the org's default composer model.
export async function PUT(req: NextRequest) {
  try {
    const auth = await getAuthContext(req, { requireOrganization: true, skipUserFetch: true })
    if (!auth) return AuthErrors.Unauthorized()
    if (!auth.organizationId) return AuthErrors.MissingOrganization()

    const modulexServerUrl = internalApi()
    if (!modulexServerUrl) {
      return NextResponse.json({ error: 'Backend URL not configured' }, { status: 500 })
    }

    const body = await req.json()

    const response = await fetch(`${modulexServerUrl}/organizations/settings/composer-llm`, {
      method: 'PUT',
      headers: createBackendHeaders(auth),
      body: JSON.stringify(body),
    })

    if (!response.ok) {
      const message = await getApiErrorMessage(response, 'Failed to update composer LLM')
      return NextResponse.json({ error: message }, { status: response.status })
    }

    return NextResponse.json(await response.json())
  } catch (error) {
    console.error('Composer LLM PUT error:', error)
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 })
  }
}
