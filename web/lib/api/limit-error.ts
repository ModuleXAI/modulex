/** Resource limits and rate limits enforced by this installation. */
export type DenialLayer = 'quota' | 'rate'

/**
 * Known denial codes. Kept as a loose union (string fallback) on purpose: the
 * backend owns the canonical list and may add codes (e.g. new rate classes)
 * without an FE change. The CTA mapper degrades gracefully on unknown codes.
 */
export type DenialCode =
  | 'quota_exceeded'
  | 'rate_limit_exceeded'
  | (string & {})

export interface DenialEnvelope {
  code: DenialCode | null
  layer: DenialLayer | string | null
  key: string | null
  current: number | null
  limit: number | null
  reason: string | null
}

export interface RateLimitInfo {
  /** X-RateLimit-Limit */
  limit: number | null
  /** X-RateLimit-Remaining */
  remaining: number | null
  /** X-RateLimit-Reset (raw header value; backend-defined epoch/seconds) */
  reset: number | null
  /** Retry-After, in seconds. Defaults applied by consumers, not here. */
  retryAfter: number | null
}

/** Generic countdown to use for a 429 that arrives without a Retry-After header. */
export const RATE_LIMIT_DEFAULT_RETRY_SECONDS = 60

const DENIAL_STATUSES = new Set([403, 429])

/**
 * A workspace resource or rate denial. Thrown by every `handleResponse()` helper for
 * a 403 / 429. Carries the full structured envelope so callers never have
 * to re-parse a human string.
 */
export class WorkspaceLimitError extends Error {
  readonly name = 'WorkspaceLimitError'
  readonly status: number
  readonly code: DenialCode | null
  readonly layer: DenialLayer | string | null
  readonly key: string | null
  readonly current: number | null
  readonly limit: number | null
  /** Human-readable fallback message from the backend, if any. */
  readonly reason: string | null
  /** Rate-limit headers — populated for 429, null otherwise. */
  readonly rate: RateLimitInfo | null

  constructor(status: number, envelope: DenialEnvelope, rate: RateLimitInfo | null) {
    super(envelope.reason || envelope.code || `Request denied (${status})`)
    this.status = status
    this.code = envelope.code
    this.layer = envelope.layer
    this.key = envelope.key
    this.current = envelope.current
    this.limit = envelope.limit
    this.reason = envelope.reason
    this.rate = rate
    // Restore the prototype chain for `instanceof` across transpilation targets.
    Object.setPrototypeOf(this, WorkspaceLimitError.prototype)
  }
}

export function isWorkspaceLimitError(error: unknown): error is WorkspaceLimitError {
  return error instanceof WorkspaceLimitError
}

function toNumber(value: unknown): number | null {
  if (typeof value === 'number' && Number.isFinite(value)) return value
  if (typeof value === 'string' && value.trim() !== '') {
    const parsed = Number(value)
    if (Number.isFinite(parsed)) return parsed
  }
  return null
}

function toStringOrNull(value: unknown): string | null {
  if (typeof value === 'string' && value.trim() !== '') return value
  return null
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null
}

/**
 * Pull the structured envelope out of a parsed error body, tolerating several
 * shapes the backend may emit:
 *   - top-level:        { code, layer, key, current, limit, reason }
 *   - FastAPI wrapped:  { detail: { code, layer, ... } }
 *   - legacy bare:      { detail: { reason: '...' } } or { detail: 'string' }
 *   - { reason: '...' } at the top level
 * Returns null when nothing envelope-like is found (caller still synthesizes a
 * minimal envelope from the status so no denial is dropped).
 */
function extractEnvelope(body: unknown): Partial<DenialEnvelope> | null {
  if (!isRecord(body)) {
    // A bare string body (e.g. plain-text detail) → treat as the reason.
    const reason = toStringOrNull(body)
    return reason ? { reason } : null
  }

  // Prefer a structured `detail` object (FastAPI custom-exception convention),
  // else fall back to the top-level body itself.
  const detail = body.detail
  const candidate = isRecord(detail) ? detail : body

  const code = toStringOrNull(candidate.code) as DenialCode | null
  const layer = toStringOrNull(candidate.layer)
  const key = toStringOrNull(candidate.key)
  const current = toNumber(candidate.current)
  const limit = toNumber(candidate.limit)
  // `detail` as a bare string is the legacy message shape.
  const reason =
    toStringOrNull(candidate.reason) ??
    toStringOrNull(candidate.message) ??
    (typeof detail === 'string' ? detail : null) ??
    toStringOrNull(body.error)

  if (code || layer || key || current !== null || limit !== null || reason) {
    return { code, layer, key, current, limit, reason }
  }
  return null
}

function parseRateHeaders(response: Response): RateLimitInfo {
  const headers = response.headers
  return {
    limit: toNumber(headers.get('X-RateLimit-Limit')),
    remaining: toNumber(headers.get('X-RateLimit-Remaining')),
    reset: toNumber(headers.get('X-RateLimit-Reset')),
    retryAfter: toNumber(headers.get('Retry-After')),
  }
}

const LAYER_BY_STATUS: Record<number, DenialLayer> = {
  403: 'quota',
  429: 'rate',
}

/**
 * Build a `WorkspaceLimitError` for a 403 / 429 response, or return null for
 * any other status (so the caller's existing string-error path still runs).
 *
 * Always returns an error for the three denial statuses — even when the body is
 * empty — by deriving the layer from the status and reading rate headers. This
 * satisfies the contract that NO 403/429 collapses to a plain string.
 */
export function parseDenialEnvelope(
  response: Response,
  body: unknown,
): WorkspaceLimitError | null {
  if (!DENIAL_STATUSES.has(response.status)) return null

  const extracted = extractEnvelope(body) ?? {}
  const rate = response.status === 429 ? parseRateHeaders(response) : null

  const envelope: DenialEnvelope = {
    code: extracted.code ?? null,
    layer: extracted.layer ?? LAYER_BY_STATUS[response.status] ?? null,
    key: extracted.key ?? null,
    current: extracted.current ?? null,
    limit: extracted.limit ?? null,
    reason: extracted.reason ?? null,
  }

  return new WorkspaceLimitError(response.status, envelope, rate)
}
