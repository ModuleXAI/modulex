/**
 * Slug rules shared by a project slug (unique per organization) and an endpoint
 * name (unique per project): lowercase letters/digits with single hyphens
 * between them, 2–64 characters, must start with a letter.
 *
 * Kept as a pure module so the create dialog can validate live without waiting
 * for the API's `invalid_slug` / `slug_conflict` round-trip.
 */

export const SLUG_MIN_LENGTH = 2
export const SLUG_MAX_LENGTH = 64

const SLUG_PATTERN = /^[a-z][a-z0-9]*(?:-[a-z0-9]+)*$/

/** Returns null when valid, otherwise a message that says how to fix it. */
export function validateSlug(value: string, noun = 'Slug'): string | null {
  const slug = value.trim()

  if (slug.length === 0) return `${noun} is required`
  if (slug.length < SLUG_MIN_LENGTH) {
    return `${noun} must be at least ${SLUG_MIN_LENGTH} characters`
  }
  if (slug.length > SLUG_MAX_LENGTH) {
    return `${noun} must be at most ${SLUG_MAX_LENGTH} characters`
  }
  if (!/^[a-z]/.test(slug)) return `${noun} must start with a lowercase letter`
  if (/[^a-z0-9-]/.test(slug)) {
    return `${noun} can only contain lowercase letters, digits and hyphens`
  }
  if (slug.endsWith('-')) return `${noun} cannot end with a hyphen`
  if (slug.includes('--')) return `${noun} cannot contain consecutive hyphens`
  if (!SLUG_PATTERN.test(slug)) {
    return `${noun} can only contain lowercase letters, digits and hyphens`
  }

  return null
}

export function isValidSlug(value: string): boolean {
  return validateSlug(value) === null
}

/**
 * Best-effort slug suggestion from a free-text name. Deliberately advisory: it
 * only prefills the field, and the user can always overwrite it. Non-ASCII
 * characters collapse to separators rather than being transliterated, so a name
 * with no ASCII letters yields '' and the user names the slug themselves.
 */
export function suggestSlug(name: string): string {
  const slug = name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^[^a-z]+/, '')
    .replace(/-+$/g, '')
    .slice(0, SLUG_MAX_LENGTH)
    .replace(/-+$/g, '')

  return slug.length >= SLUG_MIN_LENGTH ? slug : ''
}
