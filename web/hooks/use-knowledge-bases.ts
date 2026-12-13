'use client';

import { useCallback } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { knowledgeBasesAPI } from '@/lib/api/knowledge-bases';
import { useAppOrganization } from '@/hooks/use-app-organization';
import { getQueryClient } from '@/lib/query-client';
import { getSelectedOrganizationId } from '@/lib/utils/organization';
import type { KnowledgeBase, KnowledgeBasesListResponse } from '@/types/knowledge-bases';

export const knowledgeBasesKeys = {
  all: ['knowledge-bases'] as const,
  list: (orgId: string | null) => [...knowledgeBasesKeys.all, orgId] as const,
  detail: (orgId: string | null, kbId: string) =>
    [...knowledgeBasesKeys.all, orgId, 'detail', kbId] as const,
  documents: (orgId: string | null, kbId: string) =>
    [...knowledgeBasesKeys.all, orgId, 'documents', kbId] as const,
  chunks: (orgId: string | null, kbId: string, docId: string) =>
    [...knowledgeBasesKeys.all, orgId, 'chunks', kbId, docId] as const,
};

const EMPTY: KnowledgeBase[] = [];

interface UseKnowledgeBasesReturn {
  knowledgeBases: KnowledgeBase[];
  total: number;
  loading: boolean;
  error: Error | null;
  refetch: () => Promise<void>;
  getById: (id: string) => KnowledgeBase | undefined;
  getByCredentialId: (credentialId: string) => KnowledgeBase | undefined;
}

/**
 * Org-scoped knowledge-bases list, owned by React Query and shared by the settings
 * page and the builder's knowledge inspector. SWR posture (short staleTime +
 * revalidate on mount/focus/reconnect) so a revisit paints the cached snapshot
 * instantly and a KB write on either surface refreshes both (one cache, no stale
 * sibling). Reactive org id re-keys + refetches on org switch, including the
 * non-slug /settings route.
 */
export function useKnowledgeBases(): UseKnowledgeBasesReturn {
  const { organizationId, isLoading: isOrgLoading } = useAppOrganization();
  const query = useQuery<KnowledgeBasesListResponse>({
    queryKey: knowledgeBasesKeys.list(organizationId),
    queryFn: () => knowledgeBasesAPI.list(),
    enabled: !!organizationId,
    staleTime: 30 * 1000,
    gcTime: 10 * 60 * 1000,
    refetchOnMount: true,
    refetchOnWindowFocus: true,
    refetchOnReconnect: true,
  });

  const knowledgeBases = query.data?.items ?? EMPTY;
  const queryRefetch = query.refetch;
  const refetch = useCallback(async () => {
    await queryRefetch();
  }, [queryRefetch]);

  const getById = useCallback(
    (id: string): KnowledgeBase | undefined => knowledgeBases.find(kb => kb.id === id),
    [knowledgeBases]
  );
  const getByCredentialId = useCallback(
    (credentialId: string): KnowledgeBase | undefined =>
      knowledgeBases.find(kb => kb.credential_id === credentialId),
    [knowledgeBases]
  );

  return {
    knowledgeBases,
    total: query.data?.total ?? 0,
    // Org resolution counts as loading so a cold mount shows the skeleton, not a
    // one-frame empty flash before the org id is known.
    loading: query.isLoading || isOrgLoading,
    error: (query.error as Error | null) ?? null,
    refetch,
    getById,
    getByCredentialId,
  };
}

/**
 * Imperatively warm the KB list (background prefetch — CacheWarmer). Reuses
 * the hook's key + staleTime so a warmed entry counts as fresh on mount.
 */
export function prefetchKnowledgeBases(): void {
  const orgId = getSelectedOrganizationId();
  if (!orgId) return;
  void getQueryClient().prefetchQuery({
    queryKey: knowledgeBasesKeys.list(orgId),
    queryFn: () => knowledgeBasesAPI.list(),
    staleTime: 30 * 1000,
  });
}

/** Invalidate every cached knowledge-bases list — call after a KB mutation. */
export function useInvalidateKnowledgeBases() {
  const queryClient = useQueryClient();
  return () => queryClient.invalidateQueries({ queryKey: knowledgeBasesKeys.all });
}
