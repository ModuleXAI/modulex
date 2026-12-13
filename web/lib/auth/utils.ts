// Modified for the self-hosted version of ModuleX.
/**
 * Server-Side Authentication Utilities
 *
 * This module provides standardized methods for authentication and authorization
 * for server-side code (API routes only).
 *
 * For client-side utilities, use @/lib/auth/client-utils instead.
 */

import { getCurrentUser, getCurrentUserToken } from './get-current-user';

// ============================================================================
// Server-Side Utilities (API Routes)
// ============================================================================

export interface AuthContext {
  token: string;
  userId?: string;
  organizationId?: string;
}

/**
 * Get authentication context for API routes
 * Retrieves token, user ID, and optional organization ID from request
 *
 * @example
 * ```ts
 * export async function GET(request: Request) {
 *   const auth = await getAuthContext(request);
 *   if (!auth.token) {
 *     return new Response('Unauthorized', { status: 401 });
 *   }
 *   // Use auth.token, auth.userId, auth.organizationId
 * }
 * ```
 */
export async function getAuthContext(
  request: Request,
  options?: { requireOrganization?: boolean; skipUserFetch?: boolean }
): Promise<AuthContext | null> {
  const token = await getCurrentUserToken();

  if (!token) {
    return null;
  }

  const url = new URL(request.url);
  const organizationId =
    request.headers.get('X-Organization-ID') ||
    url.searchParams.get('organization_id') ||
    undefined;

  if (options?.requireOrganization && !organizationId) {
    return null;
  }

  let userId: string | undefined;

  // Skip slow currentUser() call if not needed (e.g., for browse/list endpoints)
  if (!userId && !options?.skipUserFetch) {
    const user = await getCurrentUser();
    userId = user?.id ?? undefined;
  }

  return {
    token,
    userId,
    organizationId,
  };
}

/**
 * Create standard headers for backend API calls
 *
 * @example
 * ```ts
 * const auth = await getAuthContext(request);
 * const headers = createBackendHeaders(auth);
 * const response = await fetch(`${API_URL}/endpoint`, { headers });
 * ```
 */
export function createBackendHeaders(auth: AuthContext): HeadersInit {
  const headers: HeadersInit = {
    'Authorization': `Bearer ${auth.token}`,
    'Content-Type': 'application/json',
  };

  if (auth.organizationId) {
    headers['X-Organization-ID'] = auth.organizationId;
  }

  if (auth.userId) {
    headers['X-User-ID'] = auth.userId;
  }

  return headers;
}

/**
 * Standardized error responses for API routes
 */
export const AuthErrors = {
  Unauthorized: () => new Response(
    JSON.stringify({ error: 'Unauthorized' }),
    { status: 401, headers: { 'Content-Type': 'application/json' } }
  ),

  MissingOrganization: () => new Response(
    JSON.stringify({ error: 'Organization ID is required' }),
    { status: 400, headers: { 'Content-Type': 'application/json' } }
  ),

  Forbidden: () => new Response(
    JSON.stringify({ error: 'Forbidden' }),
    { status: 403, headers: { 'Content-Type': 'application/json' } }
  ),
};
