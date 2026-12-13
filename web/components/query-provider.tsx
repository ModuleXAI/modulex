// Modified for the self-hosted version of ModuleX.
"use client"

import { QueryClientProvider } from '@tanstack/react-query'
import { useEffect } from 'react'
import { getQueryClient, purgeOrgScopedQueries } from '@/lib/query-client'

export function QueryProvider({ children }: { children: React.ReactNode }) {
  // Keep chat and catalog queries in memory only.
  const queryClient = getQueryClient()

  // The single org-switch cache authority: every org-scoped query is evicted here
  // (and only here) so the new org can't read the previous org's data. Mounted once
  // at the app root, alongside the QueryClient it purges.
  useEffect(() => {
    // Discard caches created by earlier builds.
    try { localStorage.removeItem('modulex-assistant-rq-cache') } catch { /* Storage disabled */ }
    window.addEventListener('organization-changed', purgeOrgScopedQueries)
    window.addEventListener('organization-cleared', purgeOrgScopedQueries)
    return () => {
      window.removeEventListener('organization-changed', purgeOrgScopedQueries)
      window.removeEventListener('organization-cleared', purgeOrgScopedQueries)
    }
  }, [])

  return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
}
