import { NextResponse, type NextRequest } from 'next/server'
import { internalApi } from '@/lib/backend'

// Keep the browser on its own installation. A user can explicitly open a video in search results.
function renderPage(request: NextRequest, origin: string) {
  const nonce = Buffer.from(crypto.randomUUID()).toString('base64')
  const socket = new URL(origin)
  socket.protocol = socket.protocol === 'https:' ? 'wss:' : 'ws:'
  const policy = [
    "default-src 'self'",
    `script-src 'self' 'nonce-${nonce}' 'strict-dynamic'${process.env.NODE_ENV === 'development' ? " 'unsafe-eval'" : ''}`,
    "style-src 'self' 'unsafe-inline'",
    "font-src 'self' data:",
    "img-src 'self' data: blob:",
    "media-src 'self' blob:",
    "frame-src 'self' blob: https://www.youtube-nocookie.com",
    "worker-src 'self' blob:",
    `connect-src 'self' ${socket.origin}`,
    "object-src 'none'",
    "base-uri 'none'",
    "frame-ancestors 'self'",
    "form-action 'self'",
  ].join('; ')
  const headers = new Headers(request.headers)
  headers.set('x-nonce', nonce)
  headers.set('Content-Security-Policy', policy)
  const result = NextResponse.next({ request: { headers } })
  result.headers.set('Content-Security-Policy', policy)
  result.headers.set('Cache-Control', 'private, no-store')
  return result
}

export async function proxy(request: NextRequest) {
  const origin = process.env.FRONTEND_URL || 'http://localhost:3000'
  const path = request.nextUrl.pathname
  if (!['GET', 'HEAD', 'OPTIONS'].includes(request.method) && request.headers.get('origin') !== origin) {
    return new NextResponse('Invalid origin', { status: 403 })
  }
  if (/^\/(api|vendor|backend)(\/|$)/.test(path)) return NextResponse.next()
  if (/^\/(auth|share|accept-invitation)(\/|$)/.test(path)) return renderPage(request, origin)
  const token = request.cookies.get('mx_session')?.value
  if (token?.startsWith('mx_session_')) {
    const session = await fetch(`${internalApi()}/auth/me`, {
      headers: { Authorization: `Bearer ${token}` }, cache: 'no-store', redirect: 'error',
    })
    if (session.ok) return renderPage(request, origin)
    if (session.status !== 401) return new NextResponse('Workspace unavailable', { status: 503 })
  }
  const login = new URL('/auth/login', origin)
  if (path !== '/') login.searchParams.set('redirect_url', path)
  const response = NextResponse.redirect(login)
  if (token) response.cookies.delete('mx_session')
  return response
}

export const config = {
  matcher: ['/((?!_next/static|_next/image|favicon.ico|.*\\.(?:svg|png|jpg|jpeg|gif|webp|ico|woff2|webm|mp4)$).*)'],
}
