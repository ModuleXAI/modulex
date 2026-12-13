import { toast } from 'sonner'

import {
  type WorkspaceLimitError,
  RATE_LIMIT_DEFAULT_RETRY_SECONDS,
} from '@/lib/api/limit-error'
import { useRateLimitStore } from '@/stores/rate-limit-store'
// Never surface a raw machine token (snake_case, no spaces) as user-facing copy.
function humanReason(reason: string | null): string | null {
  if (!reason) return null
  if (!reason.includes(' ') && reason.includes('_')) return null
  return reason
}

export interface DenialCtaOptions {
  /**
   * Human noun for a quota resource (e.g. 'knowledge base', 'seat'), used to
   * build "This installation allows N <noun>s" copy from the structured current/limit.
   */
  resourceLabel?: string
  /** Toast lifetime (ms). Defaults to 8000 (429 uses its own shorter window). */
  duration?: number
}

function pluralize(noun: string, count: number): string {
  if (count === 1) return noun
  return /s$|x$|z$|ch$|sh$/.test(noun) ? `${noun}es` : `${noun}s`
}

function describeQuota(error: WorkspaceLimitError, resourceLabel?: string): string {
  if (typeof error.limit === 'number' && typeof error.current === 'number') {
    const noun = resourceLabel ? ` ${pluralize(resourceLabel, error.limit)}` : ''
    return `This installation allows ${error.limit}${noun}. You currently have ${error.current}.`
  }
  return humanReason(error.reason) ?? 'Contact the installation owner to change this limit.'
}

/** True for any rate-limit denial (by status, code, or layer). */
function isRateLimit(error: WorkspaceLimitError): boolean {
  return (
    error.status === 429 ||
    error.code === 'rate_limit_exceeded' ||
    error.layer === 'rate'
  )
}

/**
 * Show the countdown toast and arm the resubmit-blocking gate for a 429.
 * Exported so a pre-send guard can reuse the exact copy without re-deriving it.
 */
export function notifyRateLimited(seconds: number): void {
  const wait = Math.max(1, Math.ceil(seconds))
  toast.error('Too many requests', {
    description: `Please wait ${wait}s before trying again.`,
    duration: Math.min(wait * 1000, 10_000),
  })
}

export function handleWorkspaceLimit(
  error: WorkspaceLimitError,
  opts: DenialCtaOptions = {},
): void {
  const duration = opts.duration ?? 8000
  if (isRateLimit(error)) {
    const seconds = error.rate?.retryAfter ?? RATE_LIMIT_DEFAULT_RETRY_SECONDS
    useRateLimitStore.getState().block(seconds)
    notifyRateLimited(seconds)
    return
  }

  toast.error('Workspace limit reached', {
    description: describeQuota(error, opts.resourceLabel), duration,
  })
}
