// Knowledge Base status types
export type KnowledgeBaseStatus = 'active' | 'processing' | 'error' | 'archived'
export type DocumentStatus = 'pending' | 'processing' | 'completed' | 'failed'

// Knowledge provider type for workflow nodes — native ModuleX KBs only
export type KnowledgeProviderType = 'modulexdb'

// Knowledge output format for workflow nodes
export type KnowledgeOutputFormat = 'chunks' | 'context' | 'both'

// Embedding configuration
export interface EmbeddingConfig {
  integration_name: string
  provider_id?: string
  model_id: string
  dimension: number
  credential_id?: string | null
}

// Chunking configuration
export interface ChunkingConfig {
  strategy: string
  chunk_size: number
  chunk_overlap: number
  separators?: string[]
}

// Main Knowledge Base type
export interface KnowledgeBase {
  id: string
  organization_id: string
  created_by_user_id: string
  credential_id: string | null
  name: string
  description: string | null
  embedding_config: EmbeddingConfig
  chunking_config: ChunkingConfig
  document_count: number
  total_chunks: number
  total_tokens: number
  status: KnowledgeBaseStatus
  created_at: string
  updated_at: string
}

// Document type
export interface KBDocument {
  id: string
  knowledge_base_id: string
  filename: string
  file_type: string
  file_size_bytes: number | null
  status: DocumentStatus
  chunk_count: number
  token_count: number
  error_message: string | null
  created_at: string
}

// Document chunk type
export interface DocumentChunk {
  id: string
  document_id: string
  chunk_index: number
  content: string
  token_count: number
  metadata?: Record<string, unknown>
}

// Search result match
export interface SearchMatch {
  chunk_id: string
  document_id: string
  document_filename: string
  chunk_index: number
  score: number
  content?: string
  metadata?: Record<string, unknown>
}

// Search result response
export interface SearchResult {
  query: string
  knowledge_base_id: string
  top_k: number
  total_matches: number
  matches: SearchMatch[]
}

// Supported file types info
export interface SupportedFileTypes {
  extensions: string[]
  mime_types: string[]
  max_file_size_bytes: number
}

// Direct-to-storage upload capability (presign → browser PUT → register)
export interface StorageStatus {
  direct_upload_supported: boolean
  max_single_put_bytes: number
  multipart_chunk_bytes: number
}

// Request body for minting a signed direct-upload URL
export interface PresignRequest {
  filename: string
  content_type: string | null
  file_size: number
  content_md5?: string | null
}

// Signed-URL response: the browser PUTs the bytes to upload_url with
// upload_headers, then registers with upload_token. All coordinates live inside
// the opaque token — pass it back verbatim.
export interface PresignResponse {
  document_id: string
  key: string
  upload_url: string
  upload_headers: Record<string, string>
  upload_token: string
  expires_in: number
}

// Organization stats
export interface KnowledgeBaseStats {
  total_knowledge_bases: number
  total_documents: number
  total_chunks: number
  total_tokens: number
}

// --- Request Types ---

// Create knowledge base request
export interface CreateKnowledgeBaseRequest {
  name: string
  description?: string
  embedding_config?: {
    integration_name: string
    provider_id?: string
    model_id: string
    dimension: number
    credential_id?: string
  }
  chunking_config?: {
    strategy?: string
    chunk_size?: number
    chunk_overlap?: number
    separators?: string[]
  }
}

// Update knowledge base request
export interface UpdateKnowledgeBaseRequest {
  name?: string
  description?: string
  embedding_config?: {
    integration_name: string
    provider_id?: string
    model_id: string
    dimension: number
    credential_id?: string
  }
}

// Search request
export interface SearchRequest {
  query: string
  top_k?: number
  min_score?: number
  filters?: Record<string, unknown>
  include_content?: boolean
  include_metadata?: boolean
}

// Multi-KB search request
export interface MultiSearchRequest {
  query: string
  knowledge_base_ids: string[]
  top_k?: number
  min_score?: number
}

// Hybrid search request
export interface HybridSearchRequest {
  query: string
  top_k?: number
  min_score?: number
  semantic_weight?: number
  keyword_weight?: number
}

// Retrieve context request (for RAG)
export interface RetrieveContextRequest {
  query: string
  top_k?: number
  min_score?: number
  max_tokens?: number
}

// Retrieve context response
export interface RetrieveContextResponse {
  context: string
  total_chunks: number
  total_tokens: number
  sources: Array<{
    document_id: string
    document_filename: string
    chunk_ids: string[]
  }>
}

// Document upload metadata
export interface DocumentUploadMetadata {
  category?: string
  version?: string
  [key: string]: unknown
}

// --- Response Types ---

// List response wrapper
export interface KnowledgeBasesListResponse {
  items: KnowledgeBase[]
  total: number
  page: number
  page_size: number
}

// Documents list response
export interface DocumentsListResponse {
  items: KBDocument[]
  total: number
}

// Document status response
export interface DocumentStatusResponse {
  id: string
  status: DocumentStatus
  chunk_count: number
  token_count: number
  error_message: string | null
}

// --- Knowledge Node Config (for workflows) ---

export interface KnowledgeNodeConfig {
  // Connection (the selected KB's credential)
  credential_id: string
  provider_type?: KnowledgeProviderType

  // Query
  query: string
  query_from_input?: boolean

  // Retrieval settings
  top_k?: number
  min_score?: number
  max_tokens?: number

  // Filtering
  document_ids?: string[]

  // Output
  output_format?: KnowledgeOutputFormat
  include_metadata?: boolean
  include_source?: boolean
}

// Knowledge node output types
export interface KnowledgeContextOutput {
  context: string
  total_chunks: number
  total_tokens: number
}

export interface KnowledgeChunksOutput {
  chunks: Array<{
    id: string
    document_id: string
    document_filename: string
    content: string
    score: number
    metadata?: Record<string, unknown>
  }>
  total_chunks: number
}

export interface KnowledgeBothOutput {
  context: string
  chunks: KnowledgeChunksOutput['chunks']
  total_chunks: number
  total_tokens: number
}

// ModulexDB KB Credential type (auto-created with KB)
export interface NativeKBCredential {
  id: string
  integration_name: 'modulexdb'
  credential_name: string
  integration_type: 'knowledge_provider'
  credentials: {
    knowledge_base_id: string
  }
}
