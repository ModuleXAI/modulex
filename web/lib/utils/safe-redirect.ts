/**
 * Open-redirect guards for the post-auth `redirect_url` query param. A
 * same-origin, root-relative path is always allowed back through; an absolute
 * URL only when its host is explicitly allowlisted. Everything else is rejected
 * and the caller falls back to `/`.
 */
function hasControlChar(value: string): boolean {
  for (let i = 0; i < value.length; i++) {
    if (value.charCodeAt(i) < 0x20) return true
  }
  return false
}

export function sanitizeReturnPath(raw: string | null | undefined): string | null {
  if (typeof raw !== 'string') return null
  const value = raw.trim()
  if (!value) return null
  if (!value.startsWith('/')) return null // must be root-relative
  if (value.startsWith('//')) return null // protocol-relative → external origin
  if (value.includes('\\')) return null // backslash tricks some browsers read as a slash
  if (value.includes('://')) return null // no embedded scheme
  if (hasControlChar(value)) return null
  return value
}

/**
 * Absolute-URL counterpart to `sanitizeReturnPath`, for the one flow that
 * legitimately hands off to another origin: Clerk acting as an OAuth provider.
 * Clerk's `/oauth/authorize` bounces the browser to `/auth/login?redirect_url=
 * <absolute Clerk FAPI url>` and expects us to send it back there once the user
 * is authenticated.
 *
 * Only https URLs whose host is on `allowedHosts` survive. Hosts are compared
 * against the parsed `URL.host`, never by substring, so the usual disguises
 * (`https://clerk.example.com@evil.com/`, backslash authorities) resolve to
 * their real host and get rejected.
 */
export function sanitizeAllowedReturnUrl(
  raw: string | null | undefined,
  allowedHosts: readonly (string | null | undefined)[]
): string | null {
  if (typeof raw !== 'string') return null
  const value = raw.trim()
  if (!value) return null
  if (hasControlChar(value)) return null

  let url: URL
  try {
    url = new URL(value) // no base: a relative value is not an absolute URL
  } catch {
    return null
  }

  if (url.protocol !== 'https:') return null
  if (url.username || url.password) return null // embedded credentials

  const host = url.host.toLowerCase()
  const allowed = allowedHosts.some(
    candidate => typeof candidate === 'string' && candidate.trim().toLowerCase() === host
  )
  return allowed ? url.toString() : null
}

/**
 * Post-auth destination for `redirect_url`: a same-origin path, or an absolute
 * https URL on an allowlisted host. Anything else is `null` and the caller
 * falls back to the default destination.
 */
export function sanitizeReturnTarget(
  raw: string | null | undefined,
  allowedHosts: readonly (string | null | undefined)[]
): string | null {
  return sanitizeReturnPath(raw) ?? sanitizeAllowedReturnUrl(raw, allowedHosts)
}
