// Modified for the self-hosted version of ModuleX.
import { describe, expect, it } from 'bun:test'
import {
  sanitizeAllowedReturnUrl,
  sanitizeReturnPath,
  sanitizeReturnTarget
} from './safe-redirect'

const CLERK_FAPI_HOST = 'login.example.test'
const APP_HOST = 'app.staging.modulex.example'
const ALLOWED = [APP_HOST, CLERK_FAPI_HOST]
const CLERK_CONTINUE_URL = `https://${CLERK_FAPI_HOST}/oauth/authorize-with-immediate-redirect?client_id=abc&state=xyz`

describe('sanitizeReturnPath', () => {
  it('allows a root-relative path', () => {
    expect(sanitizeReturnPath('/accept-invitation')).toBe('/accept-invitation')
  })

  it('allows a root-relative path with a query string', () => {
    const p = '/accept-invitation?invitation_id=8f3a2b10-0000-4000-8000-000000000000'
    expect(sanitizeReturnPath(p)).toBe(p)
  })

  it('trims surrounding whitespace', () => {
    expect(sanitizeReturnPath('  /dashboard  ')).toBe('/dashboard')
  })

  it('rejects null / undefined / empty', () => {
    expect(sanitizeReturnPath(null)).toBeNull()
    expect(sanitizeReturnPath(undefined)).toBeNull()
    expect(sanitizeReturnPath('')).toBeNull()
    expect(sanitizeReturnPath('   ')).toBeNull()
  })

  it('rejects absolute URLs (open redirect)', () => {
    expect(sanitizeReturnPath('https://evil.com')).toBeNull()
    expect(sanitizeReturnPath('http://evil.com/path')).toBeNull()
  })

  it('rejects protocol-relative URLs', () => {
    expect(sanitizeReturnPath('//evil.com')).toBeNull()
    expect(sanitizeReturnPath('//evil.com/accept')).toBeNull()
  })

  it('rejects backslash tricks', () => {
    expect(sanitizeReturnPath('/\\evil.com')).toBeNull()
    expect(sanitizeReturnPath('/foo\\bar')).toBeNull()
  })

  it('rejects an embedded scheme', () => {
    expect(sanitizeReturnPath('/redirect?to=javascript://alert(1)')).toBeNull()
  })

  it('rejects a path that does not start with /', () => {
    expect(sanitizeReturnPath('evil.com')).toBeNull()
    expect(sanitizeReturnPath('javascript:alert(1)')).toBeNull()
  })

  it('rejects control characters', () => {
    expect(sanitizeReturnPath('/foo\nbar')).toBeNull()
    expect(sanitizeReturnPath('/foo\tbar')).toBeNull()
  })
})

describe('sanitizeAllowedReturnUrl', () => {
  it('allows the Clerk OAuth continuation url, query intact', () => {
    expect(sanitizeAllowedReturnUrl(CLERK_CONTINUE_URL, ALLOWED)).toBe(CLERK_CONTINUE_URL)
  })

  it('allows an absolute same-origin app url', () => {
    const url = `https://${APP_HOST}/workflows`
    expect(sanitizeAllowedReturnUrl(url, ALLOWED)).toBe(url)
  })

  it('matches the host case-insensitively', () => {
    expect(sanitizeAllowedReturnUrl(`https://${CLERK_FAPI_HOST.toUpperCase()}/x`, ALLOWED)).toBe(
      `https://${CLERK_FAPI_HOST}/x`
    )
  })

  it('rejects a host that is not allowlisted', () => {
    expect(sanitizeAllowedReturnUrl('https://evil.com/oauth/authorize', ALLOWED)).toBeNull()
  })

  it('rejects a host that merely contains an allowlisted one', () => {
    expect(
      sanitizeAllowedReturnUrl(`https://${CLERK_FAPI_HOST}.evil.com/x`, ALLOWED)
    ).toBeNull()
    expect(sanitizeAllowedReturnUrl(`https://evil-${CLERK_FAPI_HOST}/x`, ALLOWED)).toBeNull()
  })

  it('rejects a trailing-dot spelling of an allowlisted host', () => {
    expect(sanitizeAllowedReturnUrl(`https://${CLERK_FAPI_HOST}./x`, ALLOWED)).toBeNull()
  })

  it('rejects an allowlisted host smuggled into the userinfo', () => {
    expect(sanitizeAllowedReturnUrl(`https://${CLERK_FAPI_HOST}@evil.com/`, ALLOWED)).toBeNull()
  })

  it('rejects embedded credentials even on an allowlisted host', () => {
    expect(sanitizeAllowedReturnUrl(`https://evil.com@${CLERK_FAPI_HOST}/`, ALLOWED)).toBeNull()
  })

  it('rejects non-https schemes', () => {
    expect(sanitizeAllowedReturnUrl(`http://${CLERK_FAPI_HOST}/x`, ALLOWED)).toBeNull()
    expect(sanitizeAllowedReturnUrl('javascript:alert(1)', ALLOWED)).toBeNull()
    expect(sanitizeAllowedReturnUrl(`data:text/html,<script>`, ALLOWED)).toBeNull()
  })

  it('rejects relative and protocol-relative values', () => {
    expect(sanitizeAllowedReturnUrl('/dashboard', ALLOWED)).toBeNull()
    expect(sanitizeAllowedReturnUrl(`//${CLERK_FAPI_HOST}/x`, ALLOWED)).toBeNull()
  })

  it('rejects null / undefined / empty / control characters', () => {
    expect(sanitizeAllowedReturnUrl(null, ALLOWED)).toBeNull()
    expect(sanitizeAllowedReturnUrl(undefined, ALLOWED)).toBeNull()
    expect(sanitizeAllowedReturnUrl('   ', ALLOWED)).toBeNull()
    expect(sanitizeAllowedReturnUrl(`https://${CLERK_FAPI_HOST}/x\nevil`, ALLOWED)).toBeNull()
  })

  it('ignores empty allowlist entries (unresolved Clerk host)', () => {
    expect(sanitizeAllowedReturnUrl(CLERK_CONTINUE_URL, [APP_HOST, null])).toBeNull()
    expect(sanitizeAllowedReturnUrl('https://evil.com/', [null, undefined])).toBeNull()
    expect(sanitizeAllowedReturnUrl('https:///', [null, undefined])).toBeNull()
  })
})

describe('sanitizeReturnTarget', () => {
  it('keeps root-relative paths working', () => {
    expect(sanitizeReturnTarget('/accept-invitation', ALLOWED)).toBe('/accept-invitation')
  })

  it('forwards an allowlisted absolute url', () => {
    expect(sanitizeReturnTarget(CLERK_CONTINUE_URL, ALLOWED)).toBe(CLERK_CONTINUE_URL)
  })

  it('falls back to null for everything else', () => {
    expect(sanitizeReturnTarget('https://evil.com/', ALLOWED)).toBeNull()
    expect(sanitizeReturnTarget('//evil.com', ALLOWED)).toBeNull()
    expect(sanitizeReturnTarget(undefined, ALLOWED)).toBeNull()
  })
})
