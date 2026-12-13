// Modified for the self-hosted version of ModuleX.
import { MutationCache, QueryClient, isServer } from '@tanstack/react-query'
import { isWorkspaceLimitError } from '@/lib/api/limit-error'
import { handleWorkspaceLimit } from '@/lib/limits/notice'

// Limit denials (403/429) are deterministic, not transient — never retry.
function isLimitDenialStatus(error: unknown): boolean {
  if (isWorkspaceLimitError(error)) return true
  const status = (error as { status?: number } | null)?.status
  return status === 403 || status === 429
}

function makeQueryClient(): QueryClient {
  return new QueryClient({
    // Only surface one notice when a mutation also provides a specific error handler.
    mutationCache: new MutationCache({
      onError: (error, _variables, _context, mutation) => {
        if (mutation.options.meta?.skipGlobalDenialCta) return
        if (isWorkspaceLimitError(error)) handleWorkspaceLimit(error)
      },
    }),
    defaultOptions: {
      queries: {
        staleTime: 5 * 60 * 1000, // 5 minutes
        gcTime: 30 * 60 * 1000, // 30 minutes
        refetchOnWindowFocus: false,
        refetchOnMount: false,
        retry: (failureCount, error) =>
          isLimitDenialStatus(error) ? false : failureCount < 1,
      },
    },
  })
}

let browserQueryClient: QueryClient | undefined

/**
 * Official TanStack Next.js pattern: a fresh QueryClient per server request, a
 * single shared client in the browser. The browser singleton is what lets
 * React-free modules — specifically the assistant Zustand store — read the cache
 * (seed the open chat for an instant switch) and write it back (setQueryData on
 * `done`) without going through a React hook. The provider uses this same getter,
 * so the store and the persisted PersistQueryClientProvider share one instance.
 */
export function getQueryClient(): QueryClient {
  if (isServer) return makeQueryClient()
  if (!browserQueryClient) browserQueryClient = makeQueryClient()
  return browserQueryClient
}

/**
 * Query-key roots that survive an organization switch. Everything else is
 * org-scoped (or org-derived) and gets evicted so the new org never reads the
 * previous org's data. Only genuinely user/global queries belong here.
 *
 * `my-organizations` is the list of orgs the signed-in user belongs to — it is
 * user-scoped, not org-scoped, and purging it would flash the org switcher's own
 * data at the very moment you switch.
 */
const ORG_SWITCH_KEEP_ROOTS = new Set<string>(['my-organizations'])

/**
 * The single authority for clearing cached server state on an organization switch.
 * Wired once from the QueryProvider for both `organization-changed` and
 * `organization-cleared`. Org-scoped keys already re-key via useAppOrganization, so
 * active observers refetch fresh under the new org; this eviction additionally drops
 * the lingering old-org entries from memory and the persisted blob, and covers the
 * flat-keyed exceptions whose key omits the org id (assistant chats, api-keys) which
 * would otherwise keep serving the previous org's data.
 *
 * Keep-list rather than purge-list on purpose: the safe default is to evict, so a
 * future org-scoped query that nobody remembers to register costs one harmless
 * refetch, never a cross-org staleness bug.
 */
export function purgeOrgScopedQueries(): void {
  if (isServer) return
  getQueryClient().removeQueries({
    predicate: (query) => !ORG_SWITCH_KEEP_ROOTS.has(query.queryKey[0] as string),
  })
}
