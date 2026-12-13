// Files product (org-scoped file store with folders, quota, soft-delete)

export type FileScope = 'active' | 'archived'

export interface FileRecord {
  id: string
  organization_id: string
  key: string
  original_name: string
  content_type: string | null
  size: number
  folder_id: string | null
  context: string
  deleted_at: string | null
  uploaded_at: string
  updated_at: string
}

export interface FolderRecord {
  id: string
  organization_id: string
  name: string
  parent_id: string | null
  /** Materialized server-side from the parent chain on every read — never computed client-side. */
  path: string
  sort_order: number
  deleted_at: string | null
  created_at: string
  updated_at: string
}

export interface FilesListResponse {
  items: FileRecord[]
  total: number
  page: number
  page_size: number
}

export interface FilePresignRequest {
  filename: string
  content_type?: string | null
  file_size: number
  folder_id?: string | null
}

// Signed-URL response: the browser PUTs the bytes to upload_url with
// upload_headers, then registers with upload_token. All coordinates live inside
// the opaque token — pass it back verbatim.
export interface FilePresignResponse {
  file_id: string
  key: string
  upload_url: string
  upload_headers: Record<string, string>
  upload_token: string
  expires_in: number
}

// download_url is a relative in-app path (/storage/serve/<key>), not a signed
// capability URL — it must be fetched through the BFF with auth headers.
export interface FileDownloadResponse {
  download_url: string
  file_name: string
  expires_in: number
}

export interface MoveResult {
  moved: { files: number; folders: number }
}

export interface ArchiveResult {
  deleted: { folders: number; files: number }
}

export interface StorageUsage {
  used_bytes: number
  /** null = unlimited */
  cap_bytes: number | null
}
