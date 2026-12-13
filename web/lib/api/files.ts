// Modified for the self-hosted version of ModuleX.
import type {
  ArchiveResult,
  FileDownloadResponse,
  FilePresignResponse,
  FileRecord,
  FileScope,
  FilesListResponse,
  FolderRecord,
  MoveResult,
  StorageUsage,
} from '@/types/files'
import { getSelectedOrganizationId } from '@/lib/utils/organization'
import { handleResponse, xhrPut } from '@/lib/api/http'

export const MAX_FILE_UPLOAD_BYTES = 50 * 1024 * 1024

function requireOrgId(): string {
  const organizationId = getSelectedOrganizationId()
  if (!organizationId) {
    throw new Error('No organization selected')
  }
  return organizationId
}

function jsonInit(organizationId: string, method: string, body?: unknown): RequestInit {
  return {
    method,
    headers: {
      'Content-Type': 'application/json',
      'X-Organization-ID': organizationId,
    },
    ...(body !== undefined ? { body: JSON.stringify(body) } : {}),
  }
}

export const filesAPI = {
  // ==================== Files ====================

  async list(params?: {
    scope?: FileScope
    folder_id?: string | null
    page?: number
    page_size?: number
  }): Promise<FilesListResponse> {
    const organizationId = requireOrgId()
    const searchParams = new URLSearchParams({ organization_id: organizationId })
    if (params?.scope) searchParams.set('scope', params.scope)
    if (params?.folder_id) searchParams.set('folder_id', params.folder_id)
    if (params?.page) searchParams.set('page', String(params.page))
    if (params?.page_size) searchParams.set('page_size', String(params.page_size))

    const response = await fetch(`/api/files?${searchParams}`)
    return handleResponse<FilesListResponse>(response)
  },

  async rename(id: string, name: string): Promise<FileRecord> {
    const organizationId = requireOrgId()
    const response = await fetch(
      `/api/files/${id}?organization_id=${organizationId}`,
      jsonInit(organizationId, 'PATCH', { name })
    )
    return (await handleResponse<{ file: FileRecord }>(response)).file
  },

  async archive(id: string): Promise<void> {
    const organizationId = requireOrgId()
    const response = await fetch(
      `/api/files/${id}?organization_id=${organizationId}`,
      jsonInit(organizationId, 'DELETE')
    )
    await handleResponse<{ success: boolean }>(response)
  },

  async restore(id: string): Promise<FileRecord> {
    const organizationId = requireOrgId()
    const response = await fetch(
      `/api/files/${id}/restore?organization_id=${organizationId}`,
      jsonInit(organizationId, 'POST')
    )
    return (await handleResponse<{ file: FileRecord }>(response)).file
  },

  async move(payload: {
    file_ids?: string[]
    folder_ids?: string[]
    target_folder_id?: string | null
  }): Promise<MoveResult> {
    const organizationId = requireOrgId()
    const response = await fetch(
      `/api/files/move?organization_id=${organizationId}`,
      jsonInit(organizationId, 'POST', payload)
    )
    return handleResponse<MoveResult>(response)
  },

  async bulkArchive(payload: {
    file_ids?: string[]
    folder_ids?: string[]
  }): Promise<ArchiveResult> {
    const organizationId = requireOrgId()
    const response = await fetch(
      `/api/files/bulk-archive?organization_id=${organizationId}`,
      jsonInit(organizationId, 'POST', payload)
    )
    return handleResponse<ArchiveResult>(response)
  },

  // ==================== Upload (presign → direct PUT → register) ====================

  async presign(
    meta: {
      filename: string
      content_type: string
      file_size: number
      folder_id?: string | null
    },
    signal?: AbortSignal
  ): Promise<FilePresignResponse> {
    const organizationId = requireOrgId()
    const response = await fetch(`/api/files/presigned?organization_id=${organizationId}`, {
      ...jsonInit(organizationId, 'POST', meta),
      signal,
    })
    return handleResponse<FilePresignResponse>(response)
  },

  /**
   * Finalize a direct-uploaded object as a file. Idempotent on the storage key —
   * an already-claimed key returns the existing row and charges nothing, so a
   * repeated register is success, never an error.
   */
  async register(uploadToken: string, folderId?: string | null): Promise<FileRecord> {
    const organizationId = requireOrgId()
    const response = await fetch(
      `/api/files/register?organization_id=${organizationId}`,
      jsonInit(organizationId, 'POST', {
        upload_token: uploadToken,
        ...(folderId ? { folder_id: folderId } : {}),
      })
    )
    return (await handleResponse<{ file: FileRecord }>(response)).file
  },

  /**
   * Mint a scoped upload, stream it to the selected storage and finalize it.
   */
  async upload(
    file: File,
    options?: {
      folderId?: string | null
      onProgress?: (fraction: number) => void
      signal?: AbortSignal
    }
  ): Promise<FileRecord> {
    const contentType = file.type || 'application/octet-stream'

    const presigned = await filesAPI.presign(
      {
        filename: file.name,
        content_type: contentType,
        file_size: file.size,
        ...(options?.folderId ? { folder_id: options.folderId } : {}),
      },
      options?.signal
    )

    await xhrPut(
      presigned.upload_url,
      file,
      { ...presigned.upload_headers, 'Content-Type': contentType },
      options?.onProgress,
      options?.signal
    )

    // Register is what makes the object real (owned + billed) — a cancel that
    // beat the PUT's completion must not finalize. Past this point the upload
    // is committed; aborting a register in flight couldn't uncreate it anyway.
    if (options?.signal?.aborted) {
      throw new DOMException('Upload aborted', 'AbortError')
    }

    // Bytes are in; register is a fast finalize. Pin progress to 1 so the row
    // shows its "Finishing…" state deterministically while register resolves.
    options?.onProgress?.(1)

    return filesAPI.register(presigned.upload_token, options?.folderId)
  },

  /**
   * Overwrite a file's content in place: a second presign → PUT → finalize, with
   * PUT /files/{id}/content as the finalize step instead of register.
   */
  async replaceContent(
    id: string,
    file: File,
    options?: {
      onProgress?: (fraction: number) => void
      signal?: AbortSignal
    }
  ): Promise<FileRecord> {
    const contentType = file.type || 'application/octet-stream'

    const presigned = await filesAPI.presign(
      {
        filename: file.name,
        content_type: contentType,
        file_size: file.size,
      },
      options?.signal
    )

    await xhrPut(
      presigned.upload_url,
      file,
      { ...presigned.upload_headers, 'Content-Type': contentType },
      options?.onProgress,
      options?.signal
    )
    if (options?.signal?.aborted) {
      throw new DOMException('Upload aborted', 'AbortError')
    }
    options?.onProgress?.(1)

    const organizationId = requireOrgId()
    const response = await fetch(
      `/api/files/${id}/content?organization_id=${organizationId}`,
      jsonInit(organizationId, 'PUT', { upload_token: presigned.upload_token })
    )
    return (await handleResponse<{ file: FileRecord }>(response)).file
  },

  /**
   * Persist edited TEXT as the file's new content — the editor/agent path;
   * binary re-upload stays on replaceContent's presign flow. The endpoint
   * accepts exactly one of {content} / {upload_token} (422 otherwise). Quota
   * breach is a 403 denial envelope (upgrade CTA works unchanged); 413 is a
   * PLAIN {detail} "file too large" — a fixed request ceiling, not an
   * upgradeable denial, and parseDenialEnvelope correctly ignores it.
   */
  async saveContent(id: string, content: string, orgIdOverride?: string): Promise<FileRecord> {
    // The override exists for the org-switch flush: by the time that event
    // fires the NEW org is already the selected one, but the unsaved tail
    // belongs to the outgoing tenant and must be addressed to it.
    const organizationId = orgIdOverride ?? requireOrgId()
    const response = await fetch(
      `/api/files/${id}/content?organization_id=${organizationId}`,
      jsonInit(organizationId, 'PUT', { content })
    )
    return (await handleResponse<{ file: FileRecord }>(response)).file
  },

  // ==================== Download ====================

  /**
   * Downloads go through the BFF (the backend's download_url is a relative
   * in-app path needing auth, not a signed link). The route streams the bytes
   * back; the caller turns them into a blob URL. Never cached.
   */
  async download(id: string): Promise<{ blob: Blob; fileName: string | null }> {
    const organizationId = requireOrgId()
    const response = await fetch(
      `/api/files/${id}/download?organization_id=${organizationId}`,
      { method: 'POST', headers: { 'X-Organization-ID': organizationId } }
    )
    if (!response.ok) {
      return handleResponse<never>(response)
    }
    const encoded = response.headers.get('X-File-Name')
    const fileName = encoded ? decodeURIComponent(encoded) : null
    return { blob: await response.blob(), fileName }
  },

  // ==================== Folders ====================

  async listFolders(scope?: FileScope): Promise<FolderRecord[]> {
    const organizationId = requireOrgId()
    const searchParams = new URLSearchParams({ organization_id: organizationId })
    if (scope) searchParams.set('scope', scope)

    const response = await fetch(`/api/files/folders?${searchParams}`)
    return (await handleResponse<{ folders: FolderRecord[] }>(response)).folders ?? []
  },

  async createFolder(data: { name: string; parent_id?: string | null }): Promise<FolderRecord> {
    const organizationId = requireOrgId()
    const response = await fetch(
      `/api/files/folders?organization_id=${organizationId}`,
      jsonInit(organizationId, 'POST', data)
    )
    return (await handleResponse<{ folder: FolderRecord }>(response)).folder
  },

  async renameFolder(id: string, name: string): Promise<FolderRecord> {
    const organizationId = requireOrgId()
    const response = await fetch(
      `/api/files/folders/${id}?organization_id=${organizationId}`,
      jsonInit(organizationId, 'PATCH', { name })
    )
    return (await handleResponse<{ folder: FolderRecord }>(response)).folder
  },

  /**
   * PATCH ignores parent_id unless reparent: true rides along — parent_id: null
   * is meaningful ("move to root"), so the flag disambiguates it from "not
   * sent". Re-parenting into itself or a descendant is a backend 409.
   */
  async reparentFolder(id: string, parentId: string | null): Promise<FolderRecord> {
    const organizationId = requireOrgId()
    const response = await fetch(
      `/api/files/folders/${id}?organization_id=${organizationId}`,
      jsonInit(organizationId, 'PATCH', { parent_id: parentId, reparent: true })
    )
    return (await handleResponse<{ folder: FolderRecord }>(response)).folder
  },

  async archiveFolder(id: string): Promise<ArchiveResult> {
    const organizationId = requireOrgId()
    const response = await fetch(
      `/api/files/folders/${id}?organization_id=${organizationId}`,
      jsonInit(organizationId, 'DELETE')
    )
    return handleResponse<ArchiveResult>(response)
  },

  /** Restore returns no counts — callers refetch the lists afterwards. */
  async restoreFolder(id: string): Promise<void> {
    const organizationId = requireOrgId()
    const response = await fetch(
      `/api/files/folders/${id}/restore?organization_id=${organizationId}`,
      jsonInit(organizationId, 'POST')
    )
    await handleResponse<unknown>(response)
  },

  // ==================== Storage usage ====================

  /**
   * Shape-locked to { used_bytes, cap_bytes } (cap_bytes null = unlimited). The
   * endpoint may not exist yet — callers hide the meter on ANY error, so a
   * drifted shape throws here rather than rendering garbage.
   */
  async getUsage(): Promise<StorageUsage> {
    const organizationId = requireOrgId()
    const response = await fetch(`/api/files/usage?organization_id=${organizationId}`)
    const data = await handleResponse<Record<string, unknown>>(response)
    const used = data?.used_bytes
    const cap = data?.cap_bytes
    if (typeof used !== 'number' || (typeof cap !== 'number' && cap !== null)) {
      throw new Error('Storage usage unavailable')
    }
    return { used_bytes: used, cap_bytes: cap }
  },
}
