// Modified for the self-hosted version of ModuleX.
'use client';

import { useCallback, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { filesAPI, MAX_FILE_UPLOAD_BYTES } from '@/lib/api/files';
import { filesKeys, insertIntoFilesIndex } from '@/hooks/use-files';
import { useAppOrganization } from '@/hooks/use-app-organization';
import { isWorkspaceLimitError } from '@/lib/api/limit-error';
import { handleWorkspaceLimit } from '@/lib/limits/notice';
import { track } from '@/lib/analytics';
import { getErrorMessage } from '@/lib/utils/get-error-message';
import type { FileRecord } from '@/types/files';

export interface FileUploadItem {
  localId: string;
  file: File;
  /** Destination pinned at drop time — a retry must not re-target the folder the user has since navigated to. */
  folderId: string | null;
  /** 0..1 upload transfer progress. */
  progress: number;
  status: 'uploading' | 'failed';
  error?: string;
}

/**
 * Client-side upload queue for the Files surface (direct-to-storage is the ONLY
 * path — no buffered fallback exists). Files become optimistic rows on drop; on
 * register the returned FileRecord lands in the list cache and the row retires.
 * A 501 from presign means cloud storage is not configured in this environment:
 * the surface flips to `uploadsUnavailable` instead of failing every drop.
 */
export function useFileUploads(folderId: string | null) {
  const { organizationId } = useAppOrganization();
  const queryClient = useQueryClient();
  const [uploads, setUploads] = useState<FileUploadItem[]>([]);
  const [uploadsUnavailable, setUploadsUnavailable] = useState(false);
  const idRef = useRef(0);
  const controllersRef = useRef(new Map<string, AbortController>());
  // Post-register hooks (inline create opens the editor tab on its record) —
  // keyed off-state so a retry keeps the callback without re-arming anything.
  const onRegisteredRef = useRef(new Map<string, (record: FileRecord) => void>());

  const transfer = useCallback(
    async (localId: string, file: File, targetFolderId: string | null) => {
      const controller = new AbortController();
      controllersRef.current.set(localId, controller);
      try {
        const record = await filesAPI.upload(file, {
          folderId: targetFolderId,
          signal: controller.signal,
          onProgress: fraction => {
            setUploads(prev =>
              prev.map(u => (u.localId === localId ? { ...u, progress: fraction } : u))
            );
          },
        });

        insertIntoFilesIndex(queryClient, organizationId, record);
        queryClient.invalidateQueries({ queryKey: filesKeys.org(organizationId) });
        setUploads(prev => prev.filter(u => u.localId !== localId));
        const onRegistered = onRegisteredRef.current.get(localId);
        onRegisteredRef.current.delete(localId);
        onRegistered?.(record);
        track('file_uploaded', {
          // Extension only — split('.').pop() on a dotless name is the whole name.
          file_type: file.name.includes('.')
            ? file.name.split('.').pop()?.toLowerCase()
            : undefined,
          size_bytes: file.size,
        });
      } catch (e) {
        if (e instanceof DOMException && e.name === 'AbortError') {
          setUploads(prev => prev.filter(u => u.localId !== localId));
          return;
        }
        if (isWorkspaceLimitError(e)) {
          handleWorkspaceLimit(e, { resourceLabel: 'byte' });
        }
        if ((e as { status?: number })?.status === 501) {
          setUploadsUnavailable(true);
        }
        setUploads(prev =>
          prev.map(u =>
            u.localId === localId
              ? {
                  ...u,
                  status: 'failed',
                  error:
                    (e as { status?: number })?.status === 501
                      ? 'File uploads are unavailable in this environment'
                      : getErrorMessage(e, 'Upload failed'),
                }
              : u
          )
        );
      } finally {
        controllersRef.current.delete(localId);
      }
    },
    [organizationId, queryClient]
  );

  // targetFolderId overrides the hook-level folder for per-drop targeting
  // (tree drops land in the folder under the cursor, not the viewed one).
  const startUpload = useCallback(
    (
      files: File[],
      targetFolderId?: string | null,
      options?: { onRegistered?: (record: FileRecord) => void }
    ) => {
      const destination = targetFolderId === undefined ? folderId : targetFolderId;
      for (const file of files) {
        if (file.size > MAX_FILE_UPLOAD_BYTES) {
          toast.error('File rejected', {
            description: `${file.name}: too large (max ${Math.floor(MAX_FILE_UPLOAD_BYTES / 1024 / 1024)} MB)`,
          });
          continue;
        }
        const localId = `upload-${++idRef.current}-${Date.now()}`;
        if (options?.onRegistered) onRegisteredRef.current.set(localId, options.onRegistered);
        setUploads(prev => [
          { localId, file, folderId: destination, progress: 0, status: 'uploading' as const },
          ...prev,
        ]);
        void transfer(localId, file, destination);
      }
    },
    [transfer, folderId]
  );

  // A retry restarts from presign — the failed attempt's token/URL is stale.
  const retryUpload = useCallback(
    (localId: string) => {
      const item = uploads.find(u => u.localId === localId);
      if (!item) return;
      setUploads(prev =>
        prev.map(u =>
          u.localId === localId
            ? { ...u, status: 'uploading', progress: 0, error: undefined }
            : u
        )
      );
      void transfer(localId, item.file, item.folderId);
    },
    [uploads, transfer]
  );

  const cancelUpload = useCallback((localId: string) => {
    controllersRef.current.get(localId)?.abort();
  }, []);

  const dismissUpload = useCallback((localId: string) => {
    controllersRef.current.get(localId)?.abort();
    onRegisteredRef.current.delete(localId);
    setUploads(prev => prev.filter(u => u.localId !== localId));
  }, []);

  return { uploads, uploadsUnavailable, startUpload, retryUpload, cancelUpload, dismissUpload };
}
