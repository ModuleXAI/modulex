// Modified for the self-hosted version of ModuleX.
/**
 * Client-side JWT token cache with automatic refresh
 * Reduces latency by caching local session tokens and proactively refreshing before expiry
 *
 * Best Practices:
 * 1. Client-side decode for fast expiry checks (no network overhead)
 * 2. Reactive refresh when token expires (simpler than proactive timers)
 * 3. Automatic cache invalidation on org change
 * 4. Backend still validates signature and revocation status
 *
 * Memory Safety:
 * - Single global cache instance (no leaks)
 * - No timers needed (simpler!)
 * - Concurrent refresh prevention
 * - Event listener registered once
 */

interface CachedToken {
  token: string
  expiresAt: number // Unix timestamp in ms
  fetchedAt: number // When token was fetched (for debugging)
}

let tokenCache: CachedToken | null = null
let refreshPromise: Promise<string | null> | null = null // Shared by concurrent callers
// Bumped on clearTokenCache so an in-flight refresh from before the clear
// (e.g. the previous organization) can't repopulate the cache with its result.
let cacheGeneration = 0
let eventListenerRegistered = false // Ensure event listener is registered only once

// Configuration
const REFRESH_THRESHOLD_MS = 60000 // Refresh 60 seconds before expiry (1 minute buffer)
const MIN_TOKEN_LIFETIME_MS = 120000 // Minimum 2 minutes token lifetime to cache

/**
 * Decode JWT to get expiry time (without verification - client side only)
 *
 * NOTE: This does NOT verify the signature! Backend must always verify.
 * This is only for client-side caching optimization.
 *
 * JWT Structure: header.payload.signature
 * Payload contains: { exp, iat, nbf, ... }
 */
function getTokenExpiry(token: string): number {
  try {
    const parts = token.split('.')
    if (parts.length !== 3) {
      console.warn('[TokenCache] Invalid JWT format')
      return 0
    }

    const payload = JSON.parse(atob(parts[1]))

    if (!payload.exp) {
      console.warn('[TokenCache] JWT missing exp claim')
      return 0
    }

    return payload.exp * 1000 // Convert Unix timestamp (seconds) to ms
  } catch (error) {
    console.error('[TokenCache] Failed to decode JWT:', error)
    return 0
  }
}

/**
 * Check if cached token is still fresh
 * Returns true if token has more than REFRESH_THRESHOLD_MS until expiry
 */
function isCachedTokenFresh(now: number): boolean {
  if (!tokenCache) return false

  const timeUntilExpiry = tokenCache.expiresAt - now
  const timeUntilRefresh = timeUntilExpiry - REFRESH_THRESHOLD_MS

  return timeUntilRefresh > 0
}

/**
 * Get cached token or fetch new one from local session
 *
 * Flow:
 * 1. Check if cached token exists and is fresh
 * 2. If fresh, return cached token (fast path)
 * 3. If stale or missing, fetch from local session
 * 4. Decode and cache new token
 *
 * Memory Safety:
 * - Prevents concurrent refresh with isRefreshing flag
 * - No timers needed - reactive approach
 */
export async function getCachedAuthToken(): Promise<string | null> {
  const now = Date.now()

  // Fast path: Return cached token if still fresh
  if (tokenCache && isCachedTokenFresh(now)) {
    return tokenCache.token
  }

  // A refresh is already in flight: hand back the still-valid (merely stale)
  // cached token immediately, otherwise join the in-flight refresh.
  if (refreshPromise) {
    return tokenCache ? tokenCache.token : refreshPromise
  }

  const promise = refreshToken(now).finally(() => {
    // clearTokenCache may have replaced the slot with a newer refresh
    if (refreshPromise === promise) {
      refreshPromise = null
    }
  })
  refreshPromise = promise
  return promise
}

async function refreshToken(now: number): Promise<string | null> {
  const generation = cacheGeneration
  try {
    const { getClientAuthToken } = await import('./client-utils')
    const token = await getClientAuthToken()

    if (!token) {
      console.warn('[TokenCache] ✗ Failed to fetch token from local session')
      if (generation === cacheGeneration) {
        tokenCache = null
      }
      return null
    }

    // Decode token and validate
    const expiresAt = getTokenExpiry(token)
    const tokenLifetime = expiresAt - now

    if (expiresAt === 0 || tokenLifetime < MIN_TOKEN_LIFETIME_MS) {
      console.warn(`[TokenCache] ⚠ Token lifetime too short (${(tokenLifetime / 1000).toFixed(0)}s), not caching`)
      return token // Return but don't cache
    }

    if (generation === cacheGeneration) {
      tokenCache = { token, expiresAt, fetchedAt: now }
    }

    return token
  } catch (error) {
    console.error('[TokenCache] Error fetching token:', error)
    return null
  }
}

/**
 * Clear token cache (useful on logout or organization change)
 */
export function clearTokenCache() {
  tokenCache = null
  refreshPromise = null
  cacheGeneration++
}

/**
 * Register event listeners once
 * Prevents multiple listeners from being added
 */
function registerEventListeners() {
  if (eventListenerRegistered || typeof window === 'undefined') {
    return
  }

  window.addEventListener('organization-changed', clearTokenCache)
  eventListenerRegistered = true
}

// Register event listeners when module is imported
registerEventListeners()
