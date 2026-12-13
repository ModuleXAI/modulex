import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { listApiKeys, revokeApiKey } from '@/lib/api/api-keys'
import { track } from '@/lib/analytics'
import type { ApiKeysListResponse } from '@/types/api-keys'
import { toast } from 'sonner'

export const API_KEYS_QUERY_KEY = ['api-keys'] as const

const API_KEYS_STALE_TIME = 60 * 1000

export function useApiKeysQuery(options?: { enabled?: boolean }) {
  return useQuery<ApiKeysListResponse>({
    queryKey: API_KEYS_QUERY_KEY,
    queryFn: listApiKeys,
    enabled: options?.enabled ?? true,
    staleTime: API_KEYS_STALE_TIME,
    gcTime: 30 * 60 * 1000,
    refetchOnWindowFocus: false,
    // Paint the cached list, revalidate silently when stale (the dialog-open
    // prefetch wave usually makes this a no-op).
    refetchOnMount: true,
  })
}

export function useInvalidateApiKeys() {
  const queryClient = useQueryClient()

  return () => {
    queryClient.invalidateQueries({ queryKey: API_KEYS_QUERY_KEY })
  }
}

export function usePrefetchApiKeys() {
  const queryClient = useQueryClient()

  return () => {
    queryClient.prefetchQuery({
      queryKey: API_KEYS_QUERY_KEY,
      queryFn: listApiKeys,
      staleTime: API_KEYS_STALE_TIME,
    })
  }
}

export function useRevokeApiKey() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: (id: string) => revokeApiKey(id),
    onSuccess: () => {
      track('api_key_action', { action: 'delete' })
      toast.success('API key revoked')
      queryClient.invalidateQueries({ queryKey: API_KEYS_QUERY_KEY })
    },
    onError: error => {
      toast.error(error instanceof Error ? error.message : 'Failed to revoke API key')
    },
  })
}
