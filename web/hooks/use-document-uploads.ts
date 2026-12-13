'use client';

import { useCallback, useRef, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { knowledgeBasesAPI } from '@/lib/api/knowledge-bases';
import { knowledgeBasesKeys } from '@/hooks/use-knowledge-bases';
import { useSupportedFileTypes } from '@/hooks/use-kb-documents';
import { useAppOrganization } from '@/hooks/use-app-organization';
import { getErrorMessage } from '@/lib/utils/get-error-message';
import type { KBDocument } from '@/types/knowledge-bases';

const FALLBACK_MAX_FILE_SIZE = 50 * 1024 * 1024;

export interface UploadItem {
  localId: string;
  file: File;
  /** 0..1 upload transfer progress. */
  progress: number;
  status: 'uploading' | 'failed';
  error?: string;
}

/**
 * Client-side upload queue for one KB. Files become optimistic rows the moment
 * they are dropped; on server accept the returned KBDocument is written straight
 * into the React Query documents cache (whose processing status re-arms the
 * poll) and the local row retires. Failed transfers stay as rows with retry.
 */
export function useDocumentUploads(kbId: string) {
  const { organizationId } = useAppOrganization();
  const queryClient = useQueryClient();
  const { data: supportedTypes } = useSupportedFileTypes();
  const [uploads, setUploads] = useState<UploadItem[]>([]);
  const idRef = useRef(0);

  const validate = useCallback(
    (file: File): string | null => {
      const maxBytes = supportedTypes?.max_file_size_bytes ?? FALLBACK_MAX_FILE_SIZE;
      if (file.size > maxBytes) {
        return `File too large (max ${Math.floor(maxBytes / 1024 / 1024)} MB)`;
      }
      const ext = file.name.split('.').pop()?.toLowerCase();
      if (supportedTypes?.extensions && ext && !supportedTypes.extensions.includes(ext)) {
        return `Unsupported file type .${ext}`;
      }
      return null;
    },
    [supportedTypes]
  );

  const transfer = useCallback(
    async (localId: string, file: File) => {
      try {
        const doc = await knowledgeBasesAPI.uploadDocument(kbId, file, {
          onProgress: fraction => {
            setUploads(prev =>
              prev.map(u => (u.localId === localId ? { ...u, progress: fraction } : u))
            );
          },
        });

        queryClient.setQueryData<KBDocument[]>(
          knowledgeBasesKeys.documents(organizationId, kbId),
          docs => {
            if (!docs) return [doc];
            return docs.some(d => d.id === doc.id) ? docs : [doc, ...docs];
          }
        );
        queryClient.invalidateQueries({ queryKey: knowledgeBasesKeys.list(organizationId) });
        setUploads(prev => prev.filter(u => u.localId !== localId));
      } catch (e) {
        setUploads(prev =>
          prev.map(u =>
            u.localId === localId
              ? { ...u, status: 'failed', error: getErrorMessage(e, 'Upload failed') }
              : u
          )
        );
      }
    },
    [kbId, organizationId, queryClient]
  );

  const startUpload = useCallback(
    (files: File[]) => {
      for (const file of files) {
        const error = validate(file);
        if (error) {
          toast.error('File rejected', { description: `${file.name}: ${error}` });
          continue;
        }
        const localId = `upload-${++idRef.current}-${Date.now()}`;
        setUploads(prev => [
          { localId, file, progress: 0, status: 'uploading' as const },
          ...prev,
        ]);
        void transfer(localId, file);
      }
    },
    [validate, transfer]
  );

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
      void transfer(localId, item.file);
    },
    [uploads, transfer]
  );

  const dismissUpload = useCallback((localId: string) => {
    setUploads(prev => prev.filter(u => u.localId !== localId));
  }, []);

  return { uploads, startUpload, retryUpload, dismissUpload, supportedTypes };
}
