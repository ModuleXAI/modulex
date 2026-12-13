'use client';

import { useMemo } from 'react';
import {
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from '@tanstack/react-query';
import { filesAPI } from '@/lib/api/files';
import { useAppOrganization } from '@/hooks/use-app-organization';
import { collectSubtreeIds, folderKey } from '@/components/files/folder-tree';
import { getQueryClient } from '@/lib/query-client';
import { getSelectedOrganizationId } from '@/lib/utils/organization';
import type {
  ArchiveResult,
  FileRecord,
  FileScope,
  FilesListResponse,
  FolderRecord,
  MoveResult,
  StorageUsage,
} from '@/types/files';

export const FILES_PAGE_SIZE = 50;
// Backend hard cap (page_size le=200) — the index pages at the ceiling.
const FILES_INDEX_PAGE_SIZE = 200;

// Root 'files' is org-purged automatically (the org-switch purge is a
// keep-list); deliberately NOT in PERSISTED_QUERY_PREFIXES — this store is
// mutable and stays in-memory.
export const filesKeys = {
  all: ['files'] as const,
  org: (orgId: string | null) => [...filesKeys.all, orgId] as const,
  list: (orgId: string | null, scope: FileScope, folderId: string | null, page: number) =>
    [...filesKeys.org(orgId), 'list', scope, folderId ?? 'root', page] as const,
  // EVERY active file in the org as one flat cache entry — the tree, the node
  // pickers, and the optimistic mutation patches all share it. Separate from
  // `list` (whose key omits page_size) so the archived dialog's 50-per-page
  // entries never alias index pages.
  index: (orgId: string | null) => [...filesKeys.org(orgId), 'index'] as const,
  folders: (orgId: string | null, scope: FileScope) =>
    [...filesKeys.org(orgId), 'folders', scope] as const,
  usage: (orgId: string | null) => [...filesKeys.org(orgId), 'usage'] as const,
};

/**
 * The whole org's active files in one queryFn: page 1 reveals the total, the
 * remaining pages fan out in parallel. `GET /files` without a folder filter is
 * deliberately unfiltered server-side, so paging from 1 covers everything.
 * Deduped by id — totals can drift between page fetches; the next
 * invalidation reconciles anything a drift dropped.
 */
async function fetchFilesIndex(): Promise<FileRecord[]> {
  const first = await filesAPI.list({ scope: 'active', page: 1, page_size: FILES_INDEX_PAGE_SIZE });
  const pageCount = Math.ceil(first.total / FILES_INDEX_PAGE_SIZE);
  const rest =
    pageCount <= 1
      ? []
      : await Promise.all(
          Array.from({ length: pageCount - 1 }, (_, i) =>
            filesAPI.list({ scope: 'active', page: i + 2, page_size: FILES_INDEX_PAGE_SIZE })
          )
        );
  const seen = new Set<string>();
  const files: FileRecord[] = [];
  for (const page of [first, ...rest]) {
    for (const file of page.items) {
      if (seen.has(file.id)) continue;
      seen.add(file.id);
      files.push(file);
    }
  }
  return files;
}

const EMPTY_FILES: FileRecord[] = [];

/**
 * Optimistically-inserted rows (created folders awaiting their server id)
 * carry this prefix. The tree renders them but withholds actions that would
 * send the placeholder id to the server; pickers and move targets skip them.
 */
const PENDING_ID_PREFIX = 'pending:';

export function isPendingId(id: string): boolean {
  return id.startsWith(PENDING_ID_PREFIX);
}

/**
 * The org-wide file index. Expand/collapse in the tree is pure UI state on top
 * of this — no per-folder fetches, no inner loading rows. 30s stale +
 * refetch-on-mount keeps it honest; mutations patch it optimistically and the
 * blanket invalidation reconciles.
 */
export function useFilesIndex(enabled = true) {
  const { organizationId, isLoading: isOrgLoading } = useAppOrganization();

  const query = useQuery<FileRecord[]>({
    queryKey: filesKeys.index(organizationId),
    queryFn: fetchFilesIndex,
    enabled: enabled && !!organizationId,
    staleTime: 30 * 1000,
    refetchOnMount: true,
  });

  const files = query.data ?? EMPTY_FILES;
  const byFolder = useMemo(() => {
    const map = new Map<string, FileRecord[]>();
    for (const file of files) {
      const key = folderKey(file.folder_id);
      const group = map.get(key);
      if (group) group.push(file);
      else map.set(key, [file]);
    }
    return map;
  }, [files]);

  return {
    files,
    byFolder,
    isLoading: query.isLoading || isOrgLoading,
    isError: query.isError,
    refetch: query.refetch,
  };
}

/** Insert a fresh record at the top of the index (server order is newest-first). */
export function insertIntoFilesIndex(
  queryClient: QueryClient,
  organizationId: string | null,
  record: FileRecord
): void {
  queryClient.setQueryData<FileRecord[]>(filesKeys.index(organizationId), prev =>
    prev && !prev.some(f => f.id === record.id) ? [record, ...prev] : prev
  );
}

export function prefetchFileFolders(): void {
  const orgId = getSelectedOrganizationId();
  if (!orgId) return;
  void getQueryClient().prefetchQuery({
    queryKey: filesKeys.folders(orgId, 'active'),
    queryFn: () => filesAPI.listFolders('active'),
    staleTime: 30 * 1000,
  });
}

export function prefetchFilesIndex(): void {
  const orgId = getSelectedOrganizationId();
  if (!orgId) return;
  void getQueryClient().prefetchQuery({
    queryKey: filesKeys.index(orgId),
    queryFn: fetchFilesIndex,
    staleTime: 30 * 1000,
  });
}

export function useFilesList(scope: FileScope, folderId: string | null, page: number) {
  const { organizationId, isLoading: isOrgLoading } = useAppOrganization();

  const query = useQuery<FilesListResponse>({
    queryKey: filesKeys.list(organizationId, scope, folderId, page),
    queryFn: () =>
      filesAPI.list({
        scope,
        folder_id: folderId ?? undefined,
        page,
        page_size: FILES_PAGE_SIZE,
      }),
    enabled: !!organizationId,
    staleTime: 15 * 1000,
    refetchOnMount: true,
    // Page/folder flips keep the previous rows on screen instead of a skeleton
    // flash — but only within the same org: observer-level previousData
    // survives the org-switch cache purge, and the old tenant's rows must
    // never paint under the new tenant's shell.
    placeholderData: (previousData: FilesListResponse | undefined, previousQuery?: { queryKey: readonly unknown[] }) =>
      previousQuery?.queryKey[1] === organizationId ? previousData : undefined,
  });

  return { ...query, isLoading: query.isLoading || isOrgLoading };
}

export function useFileFolders(scope: FileScope, enabled = true) {
  const { organizationId } = useAppOrganization();

  return useQuery<FolderRecord[]>({
    queryKey: filesKeys.folders(organizationId, scope),
    queryFn: () => filesAPI.listFolders(scope),
    enabled: enabled && !!organizationId,
    staleTime: 30 * 1000,
    refetchOnMount: true,
  });
}

/**
 * Storage usage vs plan cap. The endpoint may not exist yet, and callers hide
 * the meter on ANY error — so no retries, and shape drift throws in the API
 * layer rather than rendering garbage.
 */
export function useStorageUsage() {
  const { organizationId } = useAppOrganization();

  return useQuery<StorageUsage>({
    queryKey: filesKeys.usage(organizationId),
    queryFn: () => filesAPI.getUsage(),
    enabled: !!organizationId,
    staleTime: 60 * 1000,
    retry: false,
  });
}

export function useInvalidateFiles() {
  const { organizationId } = useAppOrganization();
  const queryClient = useQueryClient();
  return () => queryClient.invalidateQueries({ queryKey: filesKeys.org(organizationId) });
}

// All files mutations share one key so onSettled can count in-flight siblings.
const FILES_MUTATION_KEY = ['files-mutation'] as const;

interface FilesMutationContext {
  /**
   * Pinned at mutate time: an org switch mid-flight must not aim the rollback,
   * the success patch, or the settle invalidation at the NEW tenant's cache.
   */
  orgId: string | null;
  patched: boolean;
  index?: FileRecord[];
  folders?: FolderRecord[];
}

/**
 * Mutations apply their cache patch BEFORE the request leaves (`optimistic`,
 * from the mutation's arguments), so the tree moves at click speed instead of
 * backend round-trip speed; an error rolls the snapshot back and the caller's
 * onError toasts. Writes whose response carries authoritative state patch
 * again in `patchCache`. The whole org files scope is invalidated when the
 * LAST in-flight files mutation settles — materialized folder paths, counters,
 * and quota can all shift on any write, so the refetch stays the source of
 * truth (and repairs whatever a rollback clobbered). Waiting for the last
 * sibling matters: an earlier mutation's refetch would resolve WITHOUT a
 * still-pending sibling's optimistic rows and blink them out of the tree.
 * Toasts stay at call sites.
 */
function useFilesMutation<TArgs, TResult>(
  mutationFn: (args: TArgs) => Promise<TResult>,
  patchCache?: (
    result: TResult,
    variables: TArgs,
    queryClient: QueryClient,
    organizationId: string | null
  ) => void,
  optimistic?: (variables: TArgs, queryClient: QueryClient, organizationId: string | null) => void
) {
  const { organizationId } = useAppOrganization();
  const queryClient = useQueryClient();

  return useMutation<TResult, Error, TArgs, FilesMutationContext>({
    mutationKey: [...FILES_MUTATION_KEY],
    mutationFn,
    onMutate: async variables => {
      const orgId = organizationId;
      if (!optimistic) return { orgId, patched: false };
      // An in-flight background refetch resolving AFTER the patch would
      // overwrite it with pre-mutation rows.
      await queryClient.cancelQueries({ queryKey: filesKeys.org(orgId) });
      const context: FilesMutationContext = {
        orgId,
        patched: true,
        index: queryClient.getQueryData<FileRecord[]>(filesKeys.index(orgId)),
        folders: queryClient.getQueryData<FolderRecord[]>(filesKeys.folders(orgId, 'active')),
      };
      optimistic(variables, queryClient, orgId);
      return context;
    },
    onError: (_error, _variables, context) => {
      if (!context?.patched) return;
      queryClient.setQueryData(filesKeys.index(context.orgId), context.index);
      queryClient.setQueryData(filesKeys.folders(context.orgId, 'active'), context.folders);
    },
    onSuccess: (result, variables, context) => {
      patchCache?.(result, variables, queryClient, context?.orgId ?? organizationId);
    },
    onSettled: (_result, _error, _variables, context) => {
      if (queryClient.isMutating({ mutationKey: [...FILES_MUTATION_KEY] }) === 1) {
        void queryClient.invalidateQueries({
          queryKey: filesKeys.org(context?.orgId ?? organizationId),
        });
      }
    },
  });
}

function patchActiveFolders(
  queryClient: QueryClient,
  organizationId: string | null,
  update: (folders: FolderRecord[]) => FolderRecord[]
): void {
  queryClient.setQueryData<FolderRecord[]>(filesKeys.folders(organizationId, 'active'), prev =>
    prev ? update(prev) : prev
  );
}

export function useRenameFile() {
  return useFilesMutation<{ id: string; name: string }, FileRecord>(
    ({ id, name }) => filesAPI.rename(id, name),
    (record, _vars, queryClient, organizationId) => {
      queryClient.setQueryData<FileRecord[]>(filesKeys.index(organizationId), prev =>
        prev?.map(f => (f.id === record.id ? record : f)) ?? prev
      );
    },
    ({ id, name }, queryClient, organizationId) => {
      queryClient.setQueryData<FileRecord[]>(filesKeys.index(organizationId), prev =>
        prev?.map(f => (f.id === id ? { ...f, original_name: name } : f)) ?? prev
      );
    }
  );
}

/**
 * Restore answers with the revived record, so the tree can show it the moment
 * the mutation resolves rather than a full refetch later — the restore call
 * runs ~2s on its own and the invalidation round-trip adds well over a second
 * more, all of it after the success toast has already claimed the file is back.
 * The invalidation still follows and stays the source of truth.
 */
export function useRestoreFile() {
  return useFilesMutation<string, FileRecord>(
    id => filesAPI.restore(id),
    (record, _vars, queryClient, organizationId) => {
      insertIntoFilesIndex(queryClient, organizationId, record);
      queryClient.setQueryData<FilesListResponse>(
        filesKeys.list(organizationId, 'archived', null, 1),
        prev =>
          !prev || !prev.items.some(f => f.id === record.id)
            ? prev
            : {
                ...prev,
                items: prev.items.filter(f => f.id !== record.id),
                total: Math.max(0, prev.total - 1),
              }
      );
    }
  );
}

export function useMoveFiles() {
  return useFilesMutation<{ file_ids: string[]; target_folder_id: string | null }, MoveResult>(
    payload => filesAPI.move(payload),
    undefined,
    ({ file_ids, target_folder_id }, queryClient, organizationId) => {
      const moved = new Set(file_ids);
      queryClient.setQueryData<FileRecord[]>(filesKeys.index(organizationId), prev =>
        prev?.map(f => (moved.has(f.id) ? { ...f, folder_id: target_folder_id } : f)) ?? prev
      );
    }
  );
}

export function useBulkArchiveFiles() {
  return useFilesMutation<{ file_ids?: string[]; folder_ids?: string[] }, ArchiveResult>(
    payload => filesAPI.bulkArchive(payload),
    undefined,
    ({ file_ids, folder_ids }, queryClient, organizationId) => {
      // A folder archive takes its whole subtree — resolve descendants off the
      // cached folder set so their files vanish with it.
      const doomedFolders = new Set<string>();
      const folders =
        queryClient.getQueryData<FolderRecord[]>(filesKeys.folders(organizationId, 'active')) ?? [];
      for (const folderId of folder_ids ?? []) {
        for (const id of collectSubtreeIds(folders, folderId)) doomedFolders.add(id);
      }
      const doomedFiles = new Set(file_ids ?? []);
      queryClient.setQueryData<FileRecord[]>(filesKeys.index(organizationId), prev =>
        prev?.filter(
          f => !doomedFiles.has(f.id) && !(f.folder_id && doomedFolders.has(f.folder_id))
        ) ?? prev
      );
      if (doomedFolders.size > 0) {
        patchActiveFolders(queryClient, organizationId, prev =>
          prev.filter(folder => !doomedFolders.has(folder.id))
        );
      }
    }
  );
}

export function useCreateFolder() {
  return useFilesMutation<
    { name: string; parent_id?: string | null; tempId?: string },
    FolderRecord
  >(
    ({ name, parent_id }) => filesAPI.createFolder({ name, parent_id }),
    (record, { tempId }, queryClient, organizationId) => {
      patchActiveFolders(queryClient, organizationId, prev => {
        const withoutTemp = tempId ? prev.filter(folder => folder.id !== tempId) : prev;
        return withoutTemp.some(folder => folder.id === record.id)
          ? withoutTemp
          : [...withoutTemp, record];
      });
    },
    ({ name, parent_id, tempId }, queryClient, organizationId) => {
      if (!tempId || !organizationId) return;
      const now = new Date().toISOString();
      patchActiveFolders(queryClient, organizationId, prev => {
        const parent = parent_id ? prev.find(folder => folder.id === parent_id) : undefined;
        const placeholder: FolderRecord = {
          id: tempId,
          organization_id: organizationId,
          name,
          parent_id: parent_id ?? null,
          path: parent ? `${parent.path}/${name}` : name,
          // Siblings sort by sort_order then name; MAX keeps the placeholder
          // at its section's end until the server assigns the real order.
          sort_order: Number.MAX_SAFE_INTEGER,
          deleted_at: null,
          created_at: now,
          updated_at: now,
        };
        return [...prev, placeholder];
      });
    }
  );
}

export function useRenameFolder() {
  return useFilesMutation<{ id: string; name: string }, FolderRecord>(
    ({ id, name }) => filesAPI.renameFolder(id, name),
    // Descendant paths go stale until the invalidation refetch lands — the
    // tree renders names, so nothing user-visible waits on it.
    (record, _vars, queryClient, organizationId) => {
      patchActiveFolders(queryClient, organizationId, prev =>
        prev.map(folder => (folder.id === record.id ? record : folder))
      );
    },
    ({ id, name }, queryClient, organizationId) => {
      patchActiveFolders(queryClient, organizationId, prev =>
        prev.map(folder => (folder.id === id ? { ...folder, name } : folder))
      );
    }
  );
}

export function useReparentFolder() {
  return useFilesMutation<{ id: string; parentId: string | null }, FolderRecord>(
    ({ id, parentId }) => filesAPI.reparentFolder(id, parentId),
    (record, _vars, queryClient, organizationId) => {
      patchActiveFolders(queryClient, organizationId, prev =>
        prev.map(folder => (folder.id === record.id ? record : folder))
      );
    },
    ({ id, parentId }, queryClient, organizationId) => {
      patchActiveFolders(queryClient, organizationId, prev =>
        prev.map(folder => (folder.id === id ? { ...folder, parent_id: parentId } : folder))
      );
    }
  );
}

export function useArchiveFolder() {
  return useFilesMutation<string, ArchiveResult>(id => filesAPI.archiveFolder(id));
}

export function useRestoreFolder() {
  return useFilesMutation<string, void>(id => filesAPI.restoreFolder(id));
}
