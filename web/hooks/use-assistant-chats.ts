// Modified for the self-hosted version of ModuleX.
'use client'

import { useEffect } from 'react'
import {
  useInfiniteQuery,
  useMutation,
  useQueryClient,
  type InfiniteData,
} from '@tanstack/react-query'
import { useUser } from '@/lib/auth/local-user'
import { assistantAPI } from '@/lib/api/assistant'
import { useAppOrganization } from '@/hooks/use-app-organization'
import { getQueryClient } from '@/lib/query-client'
import type { AssistantChatListResponse } from '@/lib/types/assistant'

/**
 * Assistant chat list — React Query owner of the user-scoped, cursor-paginated
 * chat list snapshot (formerly hand-rolled in the Zustand store).
 *
 * - `useInfiniteQuery` mirrors the backend's `{ items, next_cursor }` cursor.
 * - The snapshot is persisted to localStorage (see `components/query-provider`),
 *   so the sidebar paints instantly on cold start, then revalidates in the
 *   background — stale-while-revalidate.
 * - Revalidation is a cheap conditional GET: the stored ETag rides as
 *   `If-None-Match`; a `304` returns the exact cached page reference so React
 *   Query's structural sharing yields no re-render.
 *
 * Live run/stream state stays in the Zustand store. The store signals new-chat
 * creation via {@link ASSISTANT_CHATS_CHANGED_EVENT} (it is React-Query-free).
 */

const PAGE_SIZE = 20

export const assistantChatsKeys = {
  all: ['assistant-chats'] as const,
  // org + user scope: header-based org auth means the API call doesn't take an
  // org, but the cache MUST partition by org AND user or it leaks chats across
  // tenants/accounts (and the persisted cache would survive an org switch).
  list: (orgId: string | null, userId: string | null) =>
    [...assistantChatsKeys.all, orgId, userId] as const,
}

// Detail-snapshot key — the hydration-handoff cache that the store reads (instant
// seed) and writes (setQueryData). MUST stay in lockstep with the store's local
// detailKey and the 'assistant-chat' entry in PERSISTED_QUERY_PREFIXES. chatId is
// a UUID, so no org/user scoping is needed.
export const assistantChatDetailKey = (chatId: string) =>
  ['assistant-chat', chatId] as const

// Latest-page size for a detail prefetch — matches the store's MESSAGES_PAGE_SIZE.
const DETAIL_PAGE_SIZE = 30

// Dispatched by the store after it creates a new chat. A mounted listener
// (`useAssistantChatsSync`) invalidates the list so the new chat surfaces with
// its backend-generated title — decouples the React-free store from React Query.
export const ASSISTANT_CHATS_CHANGED_EVENT = 'assistant-chats-changed'

// Per-query-key ETag (in-memory). The persisted DATA gives instant cold paint;
// the ETag only makes background revalidation a cheap 304. It is intentionally
// not persisted — a cold start re-learns it on the first revalidation.
//
// One slot per query key (not per page) is correct because the backend validator
// is GLOBAL (count + max updated_at over the user's whole set) and React Query's
// infinite refetch loop is SERIAL: page 0 always revalidates first, so any real
// change yields a 200 that refreshes this slot to the current validator BEFORE a
// later page revalidates. If the backend ever adopted a per-page validator, this
// would need to key by pageParam instead.
const etagStore = new Map<string, string>()
const keyString = (key: readonly unknown[]) => JSON.stringify(key)

type AssistantChatsInfiniteData = InfiniteData<AssistantChatListResponse, string | null>

export function useAssistantChats() {
  const { user } = useUser()
  const { organizationId } = useAppOrganization()
  const userId = user?.id ?? null
  const queryKey = assistantChatsKeys.list(organizationId, userId)
  const queryClient = useQueryClient()

  return useInfiniteQuery({
    queryKey,
    initialPageParam: null as string | null,
    queryFn: async ({ pageParam }) => {
      const etagKey = keyString(queryKey)
      const existing = queryClient.getQueryData<AssistantChatsInfiniteData>(queryKey)
      const idx = existing?.pageParams.findIndex((p) => p === pageParam) ?? -1
      const isCachedPage = idx >= 0

      // Only revalidate (conditionally) pages we already hold. A brand-new page
      // (fetchNextPage) is fetched unconditionally so the global ETag can't 304 a
      // page we don't have cached yet.
      const etag = isCachedPage ? etagStore.get(etagKey) : undefined
      const result = await assistantAPI.listChatsConditional(
        { limit: PAGE_SIZE, cursor: pageParam },
        etag
      )

      if (result.notModified) {
        if (existing && idx >= 0) return existing.pages[idx] // stable ref ⇒ no re-render
        // Unexpected 304 without a cached page — refetch unconditionally.
        const fresh = await assistantAPI.listChatsConditional(
          { limit: PAGE_SIZE, cursor: pageParam },
          undefined
        )
        if (fresh.etag) etagStore.set(etagKey, fresh.etag)
        return fresh.data as AssistantChatListResponse
      }

      if (result.etag) etagStore.set(etagKey, result.etag)
      return result.data as AssistantChatListResponse
    },
    getNextPageParam: (last) => last.next_cursor ?? undefined,
    enabled: Boolean(organizationId && userId),
    staleTime: 30_000, // fresh for 30s, then revalidate on access/focus/reconnect
    gcTime: 30 * 60_000,
    // Override the app defaults (refetchOnMount/Focus false): SWR freshness is the
    // whole point — paint from cache, then silently revalidate.
    refetchOnMount: true,
    refetchOnWindowFocus: true,
    refetchOnReconnect: true,
  })
}

/**
 * Imperatively warm page 1 of the chat list (CacheWarmer, org switch) — but
 * only when the cache entry is EMPTY (a fresh org, or a purge just ran). If
 * data exists — including a persisted multi-page snapshot rehydrated with no
 * observer mounted — the observer's own SWR revalidation handles freshness;
 * a prefetch here would refetch the whole page chain under the prefetch's
 * options instead of the hook's. The fetch is unconditional — no ETag riding —
 * but the fresh validator is stored so the mount-time revalidation becomes a
 * cheap 304. Caller supplies the user id (Clerk's hook world doesn't reach
 * imperative helpers).
 */
export function prefetchAssistantChats(orgId: string, userId: string): void {
  const queryClient = getQueryClient()
  const queryKey = assistantChatsKeys.list(orgId, userId)
  if (queryClient.getQueryData(queryKey)) return
  void queryClient.prefetchInfiniteQuery({
    queryKey,
    initialPageParam: null as string | null,
    queryFn: async ({ pageParam }) => {
      const fresh = await assistantAPI.listChatsConditional(
        { limit: PAGE_SIZE, cursor: pageParam },
        undefined
      )
      if (fresh.etag) etagStore.set(keyString(queryKey), fresh.etag)
      return fresh.data as AssistantChatListResponse
    },
    // Must mirror the hook's shape even for a single page: a refetch of
    // existing data walks the page chain and calls getNextPageParam.
    getNextPageParam: (last: AssistantChatListResponse) => last.next_cursor ?? undefined,
    pages: 1,
    staleTime: 30_000,
  })
}

function removeChatsFromPages(
  data: AssistantChatsInfiniteData | undefined,
  ids: Set<string>
): AssistantChatsInfiniteData | undefined {
  if (!data) return data
  return {
    ...data,
    pages: data.pages.map((page) => ({
      ...page,
      items: page.items.filter((item) => !ids.has(item.id)),
    })),
  }
}

// Thrown by the delete mutation on partial/total failure. Carries the ids that
// DID delete on the backend so onError can reconcile the cache to server truth
// (failed rows reappear, succeeded rows stay gone). Bulk delete fans out N
// independent DELETEs (no batch endpoint), so partial failure is a real state.
class PartialDeleteError extends Error {
  constructor(
    public readonly succeeded: string[],
    failedCount: number,
    total: number
  ) {
    super(`${failedCount} of ${total} chats could not be deleted`)
    this.name = 'PartialDeleteError'
  }
}

/**
 * Optimistic chat deletion (single or bulk). Removes the row(s) from every
 * cached list variant immediately. On failure it reconciles to server truth:
 * restore the pre-delete snapshot, then re-remove the chats that actually
 * deleted — so only the genuinely-failed rows reappear. This mirrors the store's
 * old reconcile-on-failure but WITHOUT the page-1 refetch that would collapse a
 * paginated list. Deliberately does NOT invalidate on success.
 */
export function useDeleteAssistantChats() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (chatIds: string[]) => {
      const results = await Promise.allSettled(
        chatIds.map((id) => assistantAPI.deleteChat(id))
      )
      const succeeded = chatIds.filter((_, i) => results[i].status === 'fulfilled')
      const failedCount = chatIds.length - succeeded.length
      if (failedCount > 0) {
        throw new PartialDeleteError(succeeded, failedCount, chatIds.length)
      }
    },
    onMutate: async (chatIds: string[]) => {
      await queryClient.cancelQueries({ queryKey: assistantChatsKeys.all })
      const ids = new Set(chatIds)
      const snapshots = queryClient.getQueriesData<AssistantChatsInfiniteData>({
        queryKey: assistantChatsKeys.all,
      })
      queryClient.setQueriesData<AssistantChatsInfiniteData>(
        { queryKey: assistantChatsKeys.all },
        (data) => removeChatsFromPages(data, ids)
      )
      return { snapshots }
    },
    onError: (err, _ids, context) => {
      // Roll back to the snapshot, then keep removed the ones that DID delete on
      // the backend (partial failure) so the list converges to server truth.
      // Both setQueriesData calls run synchronously here → one render, no flash.
      context?.snapshots.forEach(([key, data]) => queryClient.setQueryData(key, data))
      const succeeded = err instanceof PartialDeleteError ? err.succeeded : []
      if (succeeded.length > 0) {
        const ids = new Set(succeeded)
        queryClient.setQueriesData<AssistantChatsInfiniteData>(
          { queryKey: assistantChatsKeys.all },
          (data) => removeChatsFromPages(data, ids)
        )
      }
    },
  })
}

/**
 * Listens for {@link ASSISTANT_CHATS_CHANGED_EVENT} (dispatched by the store on
 * new-chat creation) and invalidates the list so the new chat appears. Mount
 * once on the chat surface.
 */
export function useAssistantChatsSync() {
  const queryClient = useQueryClient()
  useEffect(() => {
    const handler = () => {
      void queryClient.invalidateQueries({ queryKey: assistantChatsKeys.all })
    }
    window.addEventListener(ASSISTANT_CHATS_CHANGED_EVENT, handler)
    return () => window.removeEventListener(ASSISTANT_CHATS_CHANGED_EVENT, handler)
  }, [queryClient])
}

/**
 * Prefetch a chat's detail snapshot on sidebar row hover/focus so the first open
 * paints instantly from cache instead of a skeleton. Idempotent — a prefetch
 * within staleTime is reused, and loadChat still revalidates on open.
 */
export function usePrefetchAssistantChat() {
  const queryClient = useQueryClient()
  return (chatId: string) => {
    void queryClient.prefetchQuery({
      queryKey: assistantChatDetailKey(chatId),
      queryFn: ({ signal }) =>
        assistantAPI.getChat(chatId, { messagesLimit: DETAIL_PAGE_SIZE, signal }),
      staleTime: 30_000,
    })
  }
}
