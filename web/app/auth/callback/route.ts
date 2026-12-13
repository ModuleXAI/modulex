import { NextResponse } from 'next/server'
import { sanitizeReturnPath } from '@/lib/utils/safe-redirect'

export async function GET(request: Request) {
  const { searchParams } = new URL(request.url)
  // redirect_url is attacker-controllable and /auth/* is a public route, so guard
  // it through the same open-redirect filter as /auth/login and /auth/sign-up:
  // only same-origin root-relative paths survive; anything else falls back to '/'.
  const returnTo = sanitizeReturnPath(searchParams.get('redirect_url')) ?? '/'

  return NextResponse.redirect(new URL(returnTo, request.url))
}
