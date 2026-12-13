/**
 * Machine-readable `error_code` vocabulary attached by the backend to the
 * assistant/composer SSE `error` and `done` events. Lets the FE distinguish a
 * transient provider blip ("offer Retry") from a real failure, instead of
 * pattern-matching the human message.
 *
 * Source of truth: brief-from-modulex/2026-06-26-assistant-sse-error-code.md
 */

export type AssistantErrorCode =
  | 'rate_limited' // ✅ retryable — provider busy
  | 'upstream_timeout' // ✅ retryable — provider took too long
  | 'upstream_unavailable' // ✅ retryable — transient provider error (5xx / drop)
  | 'timeout' // soft — whole-run 600s cap; retry reasonable but prompt may be heavy
  | 'context_overflow' // ❌ conversation too large — a blind retry fails again
  | 'model_refusal' // ❌ model declined (safety); show its wording as-is
  | 'internal' // ❌ generic backend error

// The set we surface an automatic Retry affordance for: the transient-provider
// class (the most common cause of the old opaque "Something went wrong"). The
// soft/non-retryable codes show their message without a Retry button.
const RETRYABLE_ERROR_CODES: ReadonlySet<string> = new Set<AssistantErrorCode>([
  'rate_limited',
  'upstream_timeout',
  'upstream_unavailable',
])

/**
 * True only for the retryable-provider set. A missing/unknown code is treated as
 * non-retryable (older backend builds don't send `error_code`; that maps to
 * `internal`), preserving existing behavior.
 */
export function isRetryableErrorCode(code: string | null | undefined): boolean {
  return code != null && RETRYABLE_ERROR_CODES.has(code)
}
