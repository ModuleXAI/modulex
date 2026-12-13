// Modified for the self-hosted version of ModuleX.

import { internalApi } from '@/lib/backend'
import { getAuthContext, createBackendHeaders, AuthErrors } from '@/lib/auth/utils'
import { NextRequest, NextResponse } from 'next/server'

// Manual-redirect handling + binary streaming need the Node runtime.
export const runtime = 'nodejs'

// encodeURIComponent is not an RFC 5987 encoder: it leaves ' ( ) * unescaped,
// none of which are attr-chars. Both halves of that matter here — the backend
// suffixes duplicate names as "report (1).md", so parens are the common case,
// and ' is the delimiter of the ext-value itself ("UTF-8''name"), so an
// apostrophe in a name mis-parses.
function rfc5987(value: string): string {
  return encodeURIComponent(value).replace(
    /['()*]/g,
    c => `%${c.charCodeAt(0).toString(16).toUpperCase()}`
  )
}

function contentDisposition(fileName: string): string {
  // ASCII-safe fallback for the plain filename param; the real name rides the
  // RFC 5987 filename* param.
  const fallback = fileName.replace(/[^\x20-\x7e]/g, '_').replace(/["\\]/g, '_') || 'download'
  return `attachment; filename="${fallback}"; filename*=UTF-8''${rfc5987(fileName)}`
}

/**
 * Two-hop download: mint the in-app serve path (POST /files/{id}/download),
 * then fetch it with auth. The serve endpoint answers 200 with the bytes for
 * small objects, or 302 to a short-lived storage read SAS for larger ones — the
 * SAS host must NEVER receive the Authorization header, so redirects are
 * followed manually with a bare fetch.
 */
export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ id: string }> }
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

    const { id } = await params
    const headers = createBackendHeaders(auth)

    const mintResponse = await fetch(`${modulexServerUrl}/files/${id}/download`, {
      method: 'POST',
      headers,
    })
    if (!mintResponse.ok) {
      const text = await mintResponse.text().catch(() => '')
      try {
        const json = text ? JSON.parse(text) : { error: 'Failed to download file' }
        return NextResponse.json(json, { status: mintResponse.status })
      } catch {
        return NextResponse.json(
          { error: text || 'Failed to download file' },
          { status: mintResponse.status }
        )
      }
    }
    const { download_url, file_name } = (await mintResponse.json()) as {
      download_url: string
      file_name: string
    }

    const serveResponse = await fetch(`${modulexServerUrl}${download_url}`, {
      headers,
      redirect: 'manual',
    })

    let upstream = serveResponse
    if (serveResponse.status >= 300 && serveResponse.status < 400) {
      const location = serveResponse.headers.get('location')
      if (!location) {
        return NextResponse.json({ error: 'Storage redirect missing location' }, { status: 502 })
      }
      upstream = await fetch(new URL(location, modulexServerUrl).toString())
      if (!upstream.ok) {
        return NextResponse.json({ error: 'Failed to fetch file from storage' }, { status: 502 })
      }
    } else if (!serveResponse.ok) {
      const text = await serveResponse.text().catch(() => '')
      try {
        const json = text ? JSON.parse(text) : { error: 'Failed to download file' }
        return NextResponse.json(json, { status: serveResponse.status })
      } catch {
        return NextResponse.json(
          { error: text || 'Failed to download file' },
          { status: serveResponse.status }
        )
      }
    }

    return new Response(upstream.body, {
      status: 200,
      headers: {
        'Content-Type': upstream.headers.get('content-type') ?? 'application/octet-stream',
        'Content-Disposition': contentDisposition(file_name),
        'Cache-Control': 'private, no-store',
        'X-File-Name': encodeURIComponent(file_name),
      },
    })
  } catch (error) {
    console.error('File download POST API error:', error)
    return NextResponse.json({ error: 'Internal server error' }, { status: 500 })
  }
}
