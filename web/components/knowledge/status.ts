import type { StatusKind } from '@/lib/status-styles'
import type { DocumentStatus, KnowledgeBaseStatus } from '@/types/knowledge-bases'

export const KB_STATUS_KIND: Record<KnowledgeBaseStatus, StatusKind> = {
  active: 'success',
  processing: 'processing',
  error: 'error',
  archived: 'archived'
}

export const DOC_STATUS_KIND: Record<DocumentStatus, StatusKind> = {
  pending: 'pending',
  processing: 'processing',
  completed: 'success',
  failed: 'error'
}

// A weak retrieval match is not a failure — the bottom tier reads neutral, not
// danger (red is reserved for actual errors).
export function searchScoreKind(score: number): StatusKind {
  if (score >= 0.8) return 'success'
  if (score >= 0.6) return 'warning'
  return 'archived'
}
