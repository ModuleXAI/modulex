'use client';

import { useEffect, useRef } from 'react';
import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query';
import { knowledgeBasesAPI } from '@/lib/api/knowledge-bases';
import { knowledgeBasesKeys } from '@/hooks/use-knowledge-bases';
import { useAppOrganization } from '@/hooks/use-app-organization';
import type {
  KnowledgeBase,
  KnowledgeBasesListResponse,
  KBDocument,
  DocumentChunk,
  SupportedFileTypes,
} from '@/types/knowledge-bases';

const POLL_INTERVAL_MS = 3000;
const CHUNKS_PAGE_SIZE = 100;

function hasProcessingDocs(docs: KBDocument[] | undefined): boolean {
  return !!docs?.some(d => d.status === 'pending' || d.status === 'processing');
}

/**
 * Fresh detail for one KB. Seeds from the cached list row so the panel paints
 * instantly on selection, then revalidates; polls itself while the KB reports
 * `processing` (embedding/index build lags the per-document statuses).
 */
export function useKnowledgeBase(kbId: string | null) {
  const { organizationId } = useAppOrganization();
  const queryClient = useQueryClient();

  return useQuery<KnowledgeBase>({
    queryKey: knowledgeBasesKeys.detail(organizationId, kbId ?? ''),
    queryFn: () => knowledgeBasesAPI.get(kbId!),
    enabled: !!organizationId && !!kbId,
    staleTime: 30 * 1000,
    refetchOnMount: true,
    placeholderData: () =>
      queryClient
        .getQueryData<KnowledgeBasesListResponse>(knowledgeBasesKeys.list(organizationId))
        ?.items.find(kb => kb.id === kbId),
    refetchInterval: query =>
      query.state.data?.status === 'processing' ? POLL_INTERVAL_MS : false,
  });
}

/**
 * Documents of one KB, owned by React Query. Polling is declarative: while any
 * document is pending/processing the query refetches itself every 3s and stops
 * on quiescence — no interval refs, no fingerprints. On the processing→settled
 * edge the KB detail + list are invalidated once so stats (docs/chunks/tokens)
 * catch up.
 */
export function useKBDocuments(kbId: string | null) {
  const { organizationId } = useAppOrganization();
  const queryClient = useQueryClient();

  const query = useQuery<KBDocument[]>({
    queryKey: knowledgeBasesKeys.documents(organizationId, kbId ?? ''),
    queryFn: async () => (await knowledgeBasesAPI.listDocuments(kbId!)).items ?? [],
    enabled: !!organizationId && !!kbId,
    staleTime: 15 * 1000,
    refetchOnMount: true,
    refetchInterval: q => (hasProcessingDocs(q.state.data) ? POLL_INTERVAL_MS : false),
  });

  const processing = hasProcessingDocs(query.data);
  const wasProcessingRef = useRef(processing);
  useEffect(() => {
    if (wasProcessingRef.current && !processing && kbId) {
      queryClient.invalidateQueries({
        queryKey: knowledgeBasesKeys.detail(organizationId, kbId),
      });
      queryClient.invalidateQueries({
        queryKey: knowledgeBasesKeys.list(organizationId),
      });
    }
    wasProcessingRef.current = processing;
  }, [processing, kbId, organizationId, queryClient]);

  return query;
}

/**
 * Paged chunk content for the in-panel document preview. Backend pages by
 * limit/offset with no grand total, so "has more" is inferred from a full page
 * (a document whose chunk count is an exact multiple costs one empty fetch,
 * then stops).
 */
export function useDocumentChunks(kbId: string, docId: string | null, enabled: boolean) {
  const { organizationId } = useAppOrganization();

  return useInfiniteQuery({
    queryKey: knowledgeBasesKeys.chunks(organizationId, kbId, docId ?? ''),
    queryFn: ({ pageParam }) =>
      knowledgeBasesAPI.getDocumentChunks(kbId, docId!, {
        limit: CHUNKS_PAGE_SIZE,
        offset: pageParam,
      }),
    enabled: enabled && !!organizationId && !!docId,
    initialPageParam: 0,
    getNextPageParam: (lastPage, allPages) =>
      (lastPage.chunks?.length ?? 0) === CHUNKS_PAGE_SIZE
        ? allPages.length * CHUNKS_PAGE_SIZE
        : undefined,
    staleTime: 5 * 60 * 1000,
  });
}

/** Supported upload types — global info, cached long. */
export function useSupportedFileTypes() {
  return useQuery<SupportedFileTypes>({
    queryKey: ['knowledge-bases-file-types'],
    queryFn: () => knowledgeBasesAPI.getSupportedFileTypes(),
    staleTime: 60 * 60 * 1000,
  });
}

export function useDeleteDocument(kbId: string) {
  const { organizationId } = useAppOrganization();
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (docId: string) => knowledgeBasesAPI.deleteDocument(kbId, docId),
    onSuccess: (_data, docId) => {
      queryClient.setQueryData<KBDocument[]>(
        knowledgeBasesKeys.documents(organizationId, kbId),
        docs => docs?.filter(d => d.id !== docId)
      );
      queryClient.invalidateQueries({
        queryKey: knowledgeBasesKeys.detail(organizationId, kbId),
      });
      queryClient.invalidateQueries({ queryKey: knowledgeBasesKeys.list(organizationId) });
    },
  });
}

export function useRetryDocument(kbId: string) {
  const { organizationId } = useAppOrganization();
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (docId: string) => knowledgeBasesAPI.retryDocument(kbId, docId),
    onSuccess: retried => {
      // Write the retried doc (back to pending) into the cache; its processing
      // status re-arms the documents poll automatically.
      queryClient.setQueryData<KBDocument[]>(
        knowledgeBasesKeys.documents(organizationId, kbId),
        docs => docs?.map(d => (d.id === retried.id ? retried : d))
      );
      queryClient.invalidateQueries({
        queryKey: knowledgeBasesKeys.documents(organizationId, kbId),
      });
    },
  });
}
