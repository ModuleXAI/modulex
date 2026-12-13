// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { getApiErrorMessage } from '@/lib/utils/api-error'
import { NextResponse } from 'next/server'

// Whether the backend supports direct-to-storage uploads (public passthrough)
export async function GET() {
  try {
    const modulexServerUrl = internalApi()
    if (!modulexServerUrl) {
      return NextResponse.json({ error: 'Backend URL not configured' }, { status: 500 })
    }

    const response = await fetch(`${modulexServerUrl}/knowledge-bases/info/storage-status`, {
      method: 'GET',
      headers: {
        'Content-Type': 'application/json',
      }
    })

    if (!response.ok) {
      const message = await getApiErrorMessage(response, 'Failed to fetch storage status')
      return NextResponse.json({ error: message }, { status: response.status })
    }

    const data = await response.json()
    return NextResponse.json(data)
  } catch (error) {
    console.error('Storage status GET API error:', error)
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 })
  }
}
