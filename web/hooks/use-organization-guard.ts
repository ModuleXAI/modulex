'use client'

import { useMyOrganizations } from '@/hooks/use-organizations-query'

interface UseOrganizationGuardResult {
  isLoading: boolean
  hasOrganization: boolean | null
}

// Surfaces the authenticated user's organization presence using the cached
// React Query result. The root layout server-side ensures every authenticated
// user has at least one org (see lib/auth/server-organization.ts), so this
// hook does not redirect or write cookies — it just exposes the current
// query state to client components. `enabled: false` keeps the query from
// fetching at all — callers rendering on unauthenticated routes must pass it,
// since hook rules prevent them from skipping the call itself.
export function useOrganizationGuard(options?: { enabled?: boolean }): UseOrganizationGuardResult {
  const { data, isLoading, isError } = useMyOrganizations({ enabled: options?.enabled ?? true })

  const organizations = data?.organizations ?? []
  const hasOrganization = organizations.length > 0

  return {
    isLoading,
    hasOrganization: isError ? null : hasOrganization,
  }
}
