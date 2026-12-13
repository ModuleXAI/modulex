// Modified for the self-hosted version of ModuleX.
/**
 * Client-Side Authentication Utilities
 *
 * This module provides authentication utilities specifically for client-side code.
 * These functions can be safely imported in React components and client-side code.
 */

// ============================================================================
// Client-Side Utilities
// ============================================================================

export interface GetClientAuthTokenOptions {
  maxRetries?: number
  retryDelayMs?: number
}

let pending: Promise<string | null> | null = null

export async function getClientAuthToken(options: GetClientAuthTokenOptions = {}): Promise<string | null> {
  if (typeof window === 'undefined') return null
  if (pending) return pending
  pending = (async () => {
    for (let attempt = 0; attempt <= (options.maxRetries ?? 1); attempt++) {
      try {
        const result = await fetch('/backend/local/token', {
          method: 'POST', credentials: 'same-origin', cache: 'no-store',
        })
        if (result.ok) return (await result.json()).token as string
        if (result.status < 500) return null
      } catch { /* Retry a temporary network failure. */ }
      if (attempt < (options.maxRetries ?? 1)) {
        await new Promise(resolve => setTimeout(resolve, options.retryDelayMs ?? 250))
      }
    }
    return null
  })().finally(() => { pending = null })
  return pending
}

export function getClientOrganizationId(): string | null {
  if (typeof window === 'undefined') return null;
  return localStorage.getItem('current-organization-id');
}

/**
 * Create headers for client-side fetch requests
 *
 * @example
 * ```ts
 * const headers = await createClientHeaders();
 * const response = await fetch('/api/endpoint', { headers });
 * ```
 */
export async function createClientHeaders(options?: {
  organizationId?: string;
  includeOrganization?: boolean;
}): Promise<HeadersInit> {
  const token = await getClientAuthToken();

  const headers: HeadersInit = {
    'Content-Type': 'application/json',
  };

  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }

  if (options?.includeOrganization !== false) {
    const orgId = options?.organizationId || getClientOrganizationId();
    if (orgId) {
      headers['X-Organization-ID'] = orgId;
    }
  }

  return headers;
}
