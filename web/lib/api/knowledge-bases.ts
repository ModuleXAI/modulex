// Modified for the self-hosted version of ModuleX.
import type {
  KnowledgeBase,
  KBDocument,
  DocumentChunk,
  CreateKnowledgeBaseRequest,
  UpdateKnowledgeBaseRequest,
  SearchRequest,
  SearchResult,
  KnowledgeBasesListResponse,
  DocumentsListResponse,
  DocumentStatusResponse,
  SupportedFileTypes,
  KnowledgeBaseStats,
  RetrieveContextRequest,
  RetrieveContextResponse,
  HybridSearchRequest,
  DocumentUploadMetadata,
  StorageStatus,
  PresignResponse,
} from '@/types/knowledge-bases'
import { getSelectedOrganizationId } from '@/lib/utils/organization'
import { handleResponse, xhrPut } from '@/lib/api/http'

/**
 * fetch() cannot report upload progress, so document upload rides XHR. The
 * response is rebuilt as a real Response so handleResponse (and its quota
 * denial parsing) applies unchanged.
 */
function xhrUpload<T>(
  url: string,
  formData: FormData,
  headers: Record<string, string>,
  onProgress?: (fraction: number) => void,
  signal?: AbortSignal
): Promise<T> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest()
    xhr.open('POST', url)
    for (const [key, value] of Object.entries(headers)) {
      xhr.setRequestHeader(key, value)
    }

    if (onProgress) {
      xhr.upload.onprogress = event => {
        if (event.lengthComputable && event.total > 0) {
          onProgress(Math.min(event.loaded / event.total, 1))
        }
      }
    }

    const onAbort = () => xhr.abort()
    signal?.addEventListener('abort', onAbort)

    xhr.onload = () => {
      signal?.removeEventListener('abort', onAbort)
      const nullBody = xhr.status === 204 || xhr.status === 205 || xhr.status === 304
      const responseHeaders = new Headers()
      for (const line of xhr.getAllResponseHeaders().trim().split(/[\r\n]+/)) {
        const idx = line.indexOf(': ')
        if (idx > 0) responseHeaders.append(line.slice(0, idx), line.slice(idx + 2))
      }
      const response = new Response(nullBody ? null : xhr.responseText, {
        status: xhr.status,
        statusText: xhr.statusText,
        headers: responseHeaders,
      })
      handleResponse<T>(response).then(resolve, reject)
    }
    xhr.onerror = () => {
      signal?.removeEventListener('abort', onAbort)
      reject(new Error('Network error during upload'))
    }
    xhr.onabort = () => {
      signal?.removeEventListener('abort', onAbort)
      reject(new DOMException('Upload aborted', 'AbortError'))
    }

    xhr.send(formData)
  })
}

// Direct-upload support is a process-wide capability flag (not tenant data), so
// it is memoized across the session. A failed probe resets so the next upload
// retries rather than being stuck on buffered.
let storageStatusPromise: Promise<StorageStatus> | null = null

export const knowledgeBasesAPI = {
  // ==================== Knowledge Base CRUD ====================

  /**
   * List all knowledge bases for the organization
   */
  async list(params?: { page?: number; page_size?: number }): Promise<KnowledgeBasesListResponse> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const searchParams = new URLSearchParams({ organization_id: organizationId })
    if (params?.page) searchParams.set('page', String(params.page))
    if (params?.page_size) searchParams.set('page_size', String(params.page_size))

    const response = await fetch(`/api/knowledge-bases?${searchParams}`)
    return handleResponse<KnowledgeBasesListResponse>(response)
  },

  /**
   * Get a single knowledge base by ID
   */
  async get(id: string): Promise<KnowledgeBase> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const response = await fetch(`/api/knowledge-bases/${id}?organization_id=${organizationId}`)
    return handleResponse<KnowledgeBase>(response)
  },

  /**
   * Create a new knowledge base
   */
  async create(data: CreateKnowledgeBaseRequest): Promise<KnowledgeBase> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const response = await fetch('/api/knowledge-bases', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'X-Organization-ID': organizationId,
      },
      body: JSON.stringify(data),
    })
    return handleResponse<KnowledgeBase>(response)
  },

  /**
   * Update a knowledge base
   */
  async update(id: string, data: UpdateKnowledgeBaseRequest): Promise<KnowledgeBase> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const response = await fetch(`/api/knowledge-bases/${id}?organization_id=${organizationId}`, {
      method: 'PUT',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify(data),
    })
    return handleResponse<KnowledgeBase>(response)
  },

  /**
   * Delete a knowledge base
   */
  async delete(id: string): Promise<void> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const response = await fetch(`/api/knowledge-bases/${id}?organization_id=${organizationId}`, {
      method: 'DELETE',
    })
    return handleResponse<void>(response)
  },

  /**
   * Archive a knowledge base
   */
  async archive(id: string): Promise<KnowledgeBase> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const response = await fetch(`/api/knowledge-bases/${id}/archive?organization_id=${organizationId}`, {
      method: 'POST',
    })
    return handleResponse<KnowledgeBase>(response)
  },

  /**
   * Get organization-wide knowledge base statistics
   */
  async getStats(): Promise<KnowledgeBaseStats> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const response = await fetch(`/api/knowledge-bases/stats?organization_id=${organizationId}`)
    return handleResponse<KnowledgeBaseStats>(response)
  },

  // ==================== Document Management ====================

  /**
   * List all documents in a knowledge base
   */
  async listDocuments(knowledgeBaseId: string): Promise<DocumentsListResponse> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const response = await fetch(
      `/api/knowledge-bases/${knowledgeBaseId}/documents?organization_id=${organizationId}`
    )
    return handleResponse<DocumentsListResponse>(response)
  },

  /**
   * Whether the backend supports direct-to-storage uploads. Public passthrough
   * (no org context), memoized as a session-wide capability flag.
   */
  async getStorageStatus(): Promise<StorageStatus> {
    if (!storageStatusPromise) {
      storageStatusPromise = fetch('/api/knowledge-bases/info/storage-status')
        .then(response => handleResponse<StorageStatus>(response))
        .catch(error => {
          storageStatusPromise = null
          throw error
        })
    }
    return storageStatusPromise
  },

  /**
   * Upload a document to a knowledge base. Prefers direct-to-storage (browser
   * PUT straight to object storage) when the backend supports it and the file
   * fits a single PUT; otherwise streams through the backend (buffered). Both
   * resolve to the same KBDocument, so the upload queue + document cache are
   * identical regardless of path.
   */
  async uploadDocument(
    knowledgeBaseId: string,
    file: File,
    options?: {
      metadata?: DocumentUploadMetadata
      onProgress?: (fraction: number) => void
      signal?: AbortSignal
    }
  ): Promise<KBDocument> {
    let status: StorageStatus | null = null
    try {
      status = await knowledgeBasesAPI.getStorageStatus()
    } catch {
      status = null
    }

    const canDirect =
      !!status?.direct_upload_supported && file.size <= status.max_single_put_bytes

    if (canDirect) {
      try {
        return await knowledgeBasesAPI.uploadDocumentDirect(knowledgeBaseId, file, options)
      } catch (error) {
        // Cloud storage not configured at runtime → fall back to buffered.
        if ((error as { status?: number })?.status !== 501) throw error
      }
    }

    return knowledgeBasesAPI.uploadDocumentBuffered(knowledgeBaseId, file, options)
  },

  /**
   * Direct-to-storage upload: presign → browser PUT to object storage (real byte
   * progress) → register. A retry restarts from presign (which mints a fresh
   * document + token), so a stale/expired signed URL is never reused.
   */
  async uploadDocumentDirect(
    knowledgeBaseId: string,
    file: File,
    options?: {
      onProgress?: (fraction: number) => void
      signal?: AbortSignal
    }
  ): Promise<KBDocument> {
    const contentType = file.type || 'application/octet-stream'

    const presigned = await knowledgeBasesAPI.presignDocument(knowledgeBaseId, {
      filename: file.name,
      content_type: contentType,
      file_size: file.size,
    })

    await xhrPut(
      presigned.upload_url,
      file,
      { ...presigned.upload_headers, 'Content-Type': contentType },
      options?.onProgress,
      options?.signal
    )

    // Bytes are in; register is a fast finalize. Pin progress to 1 so the row
    // shows its "Finishing…" state deterministically while register resolves.
    options?.onProgress?.(1)

    return knowledgeBasesAPI.registerDocument(knowledgeBaseId, presigned.upload_token)
  },

  /**
   * Buffered upload: streams the file through the backend as multipart/form-data.
   * Retained fallback for Tauri/desktop, no-cloud, or storage-status=false.
   */
  async uploadDocumentBuffered(
    knowledgeBaseId: string,
    file: File,
    options?: {
      metadata?: DocumentUploadMetadata
      onProgress?: (fraction: number) => void
      signal?: AbortSignal
    }
  ): Promise<KBDocument> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const formData = new FormData()
    formData.append('file', file)
    if (options?.metadata) {
      formData.append('metadata', JSON.stringify(options.metadata))
    }

    return xhrUpload<KBDocument>(
      `/api/knowledge-bases/${knowledgeBaseId}/documents?organization_id=${organizationId}`,
      formData,
      { 'X-Organization-ID': organizationId },
      options?.onProgress,
      options?.signal
    )
  },

  /**
   * Mint a short-lived signed URL to upload a document straight to object
   * storage. Admin/owner only; JSON body (not multipart).
   */
  async presignDocument(
    knowledgeBaseId: string,
    meta: { filename: string; content_type: string; file_size: number }
  ): Promise<PresignResponse> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const response = await fetch(
      `/api/knowledge-bases/${knowledgeBaseId}/documents/presign?organization_id=${organizationId}`,
      {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-Organization-ID': organizationId,
        },
        body: JSON.stringify(meta),
      }
    )
    return handleResponse<PresignResponse>(response)
  },

  /**
   * Finalize a direct-uploaded object as a KB document. Idempotent — re-calling
   * with the same token returns the existing document. Returns the same
   * KBDocument shape as the buffered upload.
   */
  async registerDocument(knowledgeBaseId: string, uploadToken: string): Promise<KBDocument> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const response = await fetch(
      `/api/knowledge-bases/${knowledgeBaseId}/documents/register?organization_id=${organizationId}`,
      {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'X-Organization-ID': organizationId,
        },
        body: JSON.stringify({ upload_token: uploadToken }),
      }
    )
    return handleResponse<KBDocument>(response)
  },

  /**
   * Get a specific document
   */
  async getDocument(knowledgeBaseId: string, documentId: string): Promise<KBDocument> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const response = await fetch(
      `/api/knowledge-bases/${knowledgeBaseId}/documents/${documentId}?organization_id=${organizationId}`
    )
    return handleResponse<KBDocument>(response)
  },

  /**
   * Delete a document from a knowledge base
   */
  async deleteDocument(knowledgeBaseId: string, documentId: string): Promise<void> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const response = await fetch(
      `/api/knowledge-bases/${knowledgeBaseId}/documents/${documentId}?organization_id=${organizationId}`,
      {
        method: 'DELETE',
      }
    )
    return handleResponse<void>(response)
  },

  /**
   * Retry processing a failed document
   */
  async retryDocument(knowledgeBaseId: string, documentId: string): Promise<KBDocument> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const response = await fetch(
      `/api/knowledge-bases/${knowledgeBaseId}/documents/${documentId}/retry?organization_id=${organizationId}`,
      {
        method: 'POST',
      }
    )
    return handleResponse<KBDocument>(response)
  },

  /**
   * Get document processing status (for polling)
   */
  async getDocumentStatus(knowledgeBaseId: string, documentId: string): Promise<DocumentStatusResponse> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const response = await fetch(
      `/api/knowledge-bases/${knowledgeBaseId}/documents/${documentId}/status?organization_id=${organizationId}`
    )
    return handleResponse<DocumentStatusResponse>(response)
  },

  /**
   * Get chunks for a document. Backend paginates by limit/offset and responds
   * with { chunks, count } where count is the size of THIS page (no grand total).
   */
  async getDocumentChunks(
    knowledgeBaseId: string,
    documentId: string,
    params?: { limit?: number; offset?: number }
  ): Promise<{ chunks: DocumentChunk[]; count: number }> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const searchParams = new URLSearchParams({ organization_id: organizationId })
    if (params?.limit != null) searchParams.set('limit', String(params.limit))
    if (params?.offset != null) searchParams.set('offset', String(params.offset))

    const response = await fetch(
      `/api/knowledge-bases/${knowledgeBaseId}/documents/${documentId}/chunks?${searchParams}`
    )
    return handleResponse<{ chunks: DocumentChunk[]; count: number }>(response)
  },

  // ==================== Search & Retrieval ====================

  /**
   * Search within a knowledge base
   */
  async search(knowledgeBaseId: string, request: SearchRequest): Promise<SearchResult> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const response = await fetch(
      `/api/knowledge-bases/${knowledgeBaseId}/search?organization_id=${organizationId}`,
      {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify(request),
      }
    )
    return handleResponse<SearchResult>(response)
  },

  /**
   * Hybrid search (semantic + keyword)
   */
  async hybridSearch(knowledgeBaseId: string, request: HybridSearchRequest): Promise<SearchResult> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const response = await fetch(
      `/api/knowledge-bases/${knowledgeBaseId}/hybrid-search?organization_id=${organizationId}`,
      {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify(request),
      }
    )
    return handleResponse<SearchResult>(response)
  },

  /**
   * Retrieve context for RAG
   */
  async retrieveContext(
    knowledgeBaseId: string,
    request: RetrieveContextRequest
  ): Promise<RetrieveContextResponse> {
    const organizationId = getSelectedOrganizationId()
    if (!organizationId) {
      throw new Error('No organization selected')
    }

    const response = await fetch(
      `/api/knowledge-bases/${knowledgeBaseId}/retrieve-context?organization_id=${organizationId}`,
      {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify(request),
      }
    )
    return handleResponse<RetrieveContextResponse>(response)
  },

  // ==================== Info ====================

  /**
   * Get supported file types for document upload
   */
  async getSupportedFileTypes(): Promise<SupportedFileTypes> {
    const response = await fetch('/api/knowledge-bases/info/supported-file-types')
    return handleResponse<SupportedFileTypes>(response)
  },
}
