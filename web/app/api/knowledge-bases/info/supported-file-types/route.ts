// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { getApiErrorMessage } from '@/lib/utils/api-error'
import { NextResponse } from 'next/server'

// Get supported file types for document upload
export async function GET() {
  try {
    const modulexServerUrl = internalApi()
    if (!modulexServerUrl) {
      return NextResponse.json({ error: 'Backend URL not configured' }, { status: 500 })
    }

    const response = await fetch(`${modulexServerUrl}/knowledge-bases/info/supported-file-types`, {
      method: 'GET',
      headers: {
        'Content-Type': 'application/json',
      }
    })

    if (!response.ok) {
      const message = await getApiErrorMessage(response, 'Failed to fetch supported file types')
      return NextResponse.json({ error: message }, { status: response.status })
    }

    const data = await response.json()
    return NextResponse.json(data)
  } catch (error) {
    console.error('Supported file types GET API error:', error)
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 })
  }
}
