'use client'

import { useQuery } from '@tanstack/react-query'
import { filesAPI } from '@/lib/api/files'
import { classifyFile, isTextKind } from '@/lib/files/file-kinds'
import { useAppOrganization } from '@/hooks/use-app-organization'

/**
 * Editor/preview content, fetched through the existing download BFF two-hop.
 * Text-backed kinds decode to a UTF-8 string; everything else stays a Blob
 * (viewers own the object-URL lifecycle). fileName comes from the response
 * header — authoritative even for tabs restored with a stale or unknown name.
 */
export interface FileContent {
  fileName: string | null
  contentType: string
  /** Authoritative byte size from the transfer — a deep-link tab's snapshot says 0. */
  size: number
  text?: string
  blob?: Blob
}

/**
 * Deliberately a SEPARATE root from filesKeys: file mutations invalidate the
 * whole 'files' org scope on every write (including each autosave), and that
 * must never re-download open blobs or push refetched text at open editors.
 * Content refreshes are explicit: saves write the known text straight into
 * this cache; binary replaces invalidate just their file's key. Org-switch
 * purging still applies (the purge is a keep-list, and this root isn't kept).
 */
export const fileContentKeys = {
  all: ['files-content'] as const,
  org: (orgId: string | null) => [...fileContentKeys.all, orgId] as const,
  file: (orgId: string | null, fileId: string) =>
    [...fileContentKeys.org(orgId), fileId] as const,
}

export function useFileContent(
  fileId: string | null,
  nameHint: string,
  contentTypeHint: string | null,
  options?: { enabled?: boolean }
) {
  const { organizationId } = useAppOrganization()

  return useQuery<FileContent>({
    queryKey: fileContentKeys.file(organizationId, fileId ?? 'none'),
    queryFn: async () => {
      const { blob, fileName } = await filesAPI.download(fileId!)
      const effectiveName = fileName || nameHint
      const contentType = contentTypeHint || blob.type || 'application/octet-stream'
      const info = classifyFile(effectiveName, contentType)
      if (isTextKind(info.kind)) {
        return { fileName, contentType, size: blob.size, text: await blob.text() }
      }
      return { fileName, contentType, size: blob.size, blob }
    },
    enabled: (options?.enabled ?? true) && !!organizationId && !!fileId,
    staleTime: 5 * 60 * 1000,
    refetchOnWindowFocus: false,
    retry: 1,
  })
}
