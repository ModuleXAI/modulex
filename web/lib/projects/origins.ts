/**
 * Per-project CORS allowlist entries. An origin is scheme + host + optional
 * port — no path, no trailing slash — because that is exactly what a browser
 * puts in the `Origin` header and what the backend compares against.
 */

/** Returns null when valid, otherwise a message that says how to fix it. */
export function validateOrigin(value: string): string | null {
  const origin = value.trim()
  if (!origin) return 'Enter an origin'

  if (origin === '*') {
    return 'A wildcard origin would allow any site to call this project — list the exact origins instead'
  }

  let url: URL
  try {
    url = new URL(origin)
  } catch {
    return 'Enter a full origin, for example https://app.example.com'
  }

  if (url.protocol !== 'https:' && url.protocol !== 'http:') {
    return 'Origin must start with https:// or http://'
  }
  if (!url.hostname) return 'Origin must include a host'
  if (url.pathname !== '/' || url.search || url.hash) {
    return 'Origin must not include a path, query or fragment'
  }
  if (url.username || url.password) return 'Origin must not include credentials'

  return null
}

/** The canonical form the backend stores: scheme://host[:port], no trailing slash. */
export function normalizeOrigin(value: string): string {
  const url = new URL(value.trim())
  return url.port ? `${url.protocol}//${url.hostname}:${url.port}` : `${url.protocol}//${url.hostname}`
}

/**
 * The project's own hostname, for the danger-zone copy about what a delete
 * permanently reserves. NOT the CNAME target — that is served as
 * `custom_domain_verification.cname_target` and points at the ingress, not at
 * this project's subdomain.
 */
export function projectHostname(baseUrl: string | null): string | null {
  if (!baseUrl) return null
  try {
    return new URL(baseUrl).hostname
  } catch {
    // base_url may already be a bare hostname rather than a full URL.
    return baseUrl.replace(/^https?:\/\//, '').replace(/\/.*$/, '') || null
  }
}
