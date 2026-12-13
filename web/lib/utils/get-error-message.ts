/**
 * Narrow an unknown caught value to a human-readable message.
 * Lets call sites use `catch (e)` (implicitly `unknown`) instead of `catch (e: any)`.
 */
export function getErrorMessage(
  error: unknown,
  fallback = 'An unexpected error occurred'
): string {
  return error instanceof Error ? error.message : fallback
}
