import { describe, expect, it } from 'bun:test'
import { classifyInvitationError } from './accept-error'

// Error shape thrown by lib/api/notifications.ts handleResponse for the
// `{ message, code }` detail; plain-string details surface as Error(message).
class FakeApiError extends Error {
  code?: string
  constructor(message: string, code?: string) {
    super(message)
    this.code = code
  }
}

describe('classifyInvitationError', () => {
  it('classifies the string detail "Invitation not found"', () => {
    const r = classifyInvitationError(new Error('Invitation not found'))
    expect(r.kind).toBe('not-found')
  })

  it('classifies email mismatch ("not authorized") as wrong-account', () => {
    const r = classifyInvitationError(new Error('You are not authorized to accept this invitation'))
    expect(r.kind).toBe('wrong-account')
  })

  it('classifies "no longer pending" and extracts the lifecycle status', () => {
    const r = classifyInvitationError(new Error('Invitation is no longer pending (status: expired)'))
    expect(r.kind).toBe('no-longer-pending')
    expect(r.invitationStatus).toBe('expired')
  })

  it('extracts an accepted status (route-them-in case)', () => {
    const r = classifyInvitationError(new Error('Invitation is no longer pending (status: accepted)'))
    expect(r.kind).toBe('no-longer-pending')
    expect(r.invitationStatus).toBe('accepted')
  })

  it('classifies "already a member"', () => {
    const r = classifyInvitationError(new Error('You are already a member of this organization'))
    expect(r.kind).toBe('already-member')
  })

  it('classifies "must be registered" as not-registered', () => {
    const r = classifyInvitationError(new Error('You must be registered to accept invitations'))
    expect(r.kind).toBe('not-registered')
  })

  it('classifies the teammates string error', () => {
    const r = classifyInvitationError(
      new Error('Your plan does not include teammates. Upgrade to PRO or higher to invite members.'),
    )
    expect(r.kind).toBe('teammates-not-allowed')
  })

  it('classifies a TEAMMATES_NOT_ALLOWED code even with an empty message', () => {
    const r = classifyInvitationError(new FakeApiError('', 'TEAMMATES_NOT_ALLOWED'))
    expect(r.kind).toBe('teammates-not-allowed')
    expect(r.message.length).toBeGreaterThan(0)
  })

  it('classifies the MAX_SEATS_NO_PLAN object detail via code', () => {
    const r = classifyInvitationError(new FakeApiError('Upgrade required', 'MAX_SEATS_NO_PLAN'))
    expect(r.kind).toBe('seat-limit')
    expect(r.code).toBe('MAX_SEATS_NO_PLAN')
  })

  it('classifies MAX_SEATS_EXCEEDED via code', () => {
    const r = classifyInvitationError(new FakeApiError('No seats left', 'MAX_SEATS_EXCEEDED'))
    expect(r.kind).toBe('seat-limit')
    expect(r.code).toBe('MAX_SEATS_EXCEEDED')
  })

  it('code takes precedence over message wording', () => {
    // message mentions "not found" but the code says seats — code wins.
    const r = classifyInvitationError(new FakeApiError('seat config not found', 'MAX_SEATS_EXCEEDED'))
    expect(r.kind).toBe('seat-limit')
  })

  it('falls back to unknown with a friendly message on a bare network error', () => {
    const r = classifyInvitationError(new Error('Failed to fetch'))
    expect(r.kind).toBe('unknown')
    expect(r.message).toBe('Failed to fetch')
  })

  it('handles a non-Error throw (string)', () => {
    const r = classifyInvitationError('Invitation not found')
    expect(r.kind).toBe('not-found')
  })

  it('handles null/undefined without throwing', () => {
    expect(classifyInvitationError(null).kind).toBe('unknown')
    expect(classifyInvitationError(undefined).kind).toBe('unknown')
    expect(classifyInvitationError(undefined).message).toBe('Something went wrong')
  })

  it('is case-insensitive on the backend wording', () => {
    expect(classifyInvitationError(new Error('INVITATION NOT FOUND')).kind).toBe('not-found')
  })
})
