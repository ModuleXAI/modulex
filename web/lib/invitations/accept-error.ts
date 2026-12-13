/**
 * Maps a failed `POST /auth/invitations/{id}/accept` into a discriminated kind
 * the accept-invitation page can branch on. The backend returns HTTP 400 with a
 * `detail` that is either a plain string (most cases) or `{ message, code }` for
 * seat-limit failures; `lib/api/notifications.ts` surfaces both via an `ApiError`
 * carrying `.message` (always) and `.code` (when present). This classifier
 * duck-types those fields so it also degrades gracefully on a network/unknown
 * error (no `.code`, empty `.message`).
 */

export type InvitationErrorKind =
  | 'not-found'
  | 'wrong-account'
  | 'no-longer-pending'
  | 'already-member'
  | 'not-registered'
  | 'teammates-not-allowed'
  | 'seat-limit'
  | 'unknown'

export interface ClassifiedInvitationError {
  kind: InvitationErrorKind
  message: string
  code?: string
  /** For `no-longer-pending`: the lifecycle status parsed from the message (e.g. `accepted`, `expired`, `canceled`). */
  invitationStatus?: string
}

const SEAT_CODES = new Set(['MAX_SEATS_NO_PLAN', 'MAX_SEATS_EXCEEDED'])

function readErrorFields(error: unknown): { message: string; code?: string } {
  if (typeof error === 'string') return { message: error }
  if (error && typeof error === 'object') {
    const e = error as { message?: unknown; code?: unknown }
    return {
      message: typeof e.message === 'string' ? e.message : '',
      code: typeof e.code === 'string' ? e.code : undefined,
    }
  }
  return { message: '' }
}

export function classifyInvitationError(error: unknown): ClassifiedInvitationError {
  const { message, code } = readErrorFields(error)
  const lower = message.toLowerCase()

  // Code first — the only fully reliable signal the backend gives us.
  if (code && SEAT_CODES.has(code)) {
    return { kind: 'seat-limit', code, message: message || 'This workspace has reached its seat limit.' }
  }
  if (code === 'TEAMMATES_NOT_ALLOWED') {
    return { kind: 'teammates-not-allowed', code, message: message || "This workspace's plan does not include teammates." }
  }

  // Otherwise match on the backend's string `detail`. Substring (not equality)
  // so minor backend wording changes don't silently fall through to `unknown`.
  if (lower.includes('not found')) {
    return { kind: 'not-found', message: message || 'Invitation not found.' }
  }
  if (lower.includes('not authorized')) {
    return { kind: 'wrong-account', message: message || 'You are not authorized to accept this invitation.' }
  }
  if (lower.includes('no longer pending')) {
    const status = /\(status:\s*([^)]+)\)/i.exec(message)?.[1]?.trim().toLowerCase()
    return { kind: 'no-longer-pending', invitationStatus: status, message: message || 'This invitation is no longer pending.' }
  }
  if (lower.includes('already a member')) {
    return { kind: 'already-member', message: message || 'You are already a member of this workspace.' }
  }
  if (lower.includes('must be registered')) {
    return { kind: 'not-registered', message: message || 'You must be registered to accept invitations.' }
  }
  if (lower.includes('teammates')) {
    return { kind: 'teammates-not-allowed', code, message }
  }
  if (lower.includes('seat')) {
    return { kind: 'seat-limit', code, message }
  }

  return { kind: 'unknown', code, message: message || 'Something went wrong' }
}
