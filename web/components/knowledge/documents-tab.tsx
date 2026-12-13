'use client'

import * as React from 'react'
import { AnimatePresence } from 'motion/react'
import { FileText, Loader2, RefreshCw, Upload } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { EmptyState } from '@/components/ui/empty-state'
import { QueryErrorState } from '@/components/ui/query-error-state'
import { Skeleton } from '@/components/ui/skeleton'
import { UploadDropzone } from '@/components/knowledge/document-upload'
import { DocumentRow, UploadRow } from '@/components/knowledge/document-row'
import { useKBDocuments } from '@/hooks/use-kb-documents'
import { useDocumentUploads } from '@/hooks/use-document-uploads'
import { getErrorMessage } from '@/lib/utils/get-error-message'
import { statusTextClass } from '@/lib/status-styles'
import { cn } from '@/lib/utils'
import type { KBDocument, KnowledgeBase } from '@/types/knowledge-bases'

function DocumentListSkeleton() {
  return (
    <div className="space-y-2">
      {[...Array(3)].map((_, i) => (
        <div key={i} className="flex items-center gap-3 rounded-lg border border-fill-2 p-3">
          <Skeleton className="h-8 w-8 rounded-lg" />
          <div className="flex-1 space-y-1.5">
            <Skeleton className="h-3.5 w-48" />
            <Skeleton className="h-2.5 w-32" />
          </div>
          <Skeleton className="h-5 w-14 rounded-full" />
        </div>
      ))}
    </div>
  )
}

export function DocumentsTab({
  kb,
  onPreview,
  onDeleteRequest,
  onRetryDocument,
}: {
  kb: KnowledgeBase
  onPreview: (docId: string) => void
  onDeleteRequest: (doc: KBDocument) => void
  onRetryDocument: (docId: string) => void
}) {
  const documentsQuery = useKBDocuments(kb.id)
  const { uploads, startUpload, retryUpload, dismissUpload, supportedTypes } =
    useDocumentUploads(kb.id)

  const [dragActive, setDragActive] = React.useState(false)
  const dragDepthRef = React.useRef(0)

  const documents = React.useMemo(
    () =>
      [...(documentsQuery.data ?? [])].sort(
        (a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime()
      ),
    [documentsQuery.data]
  )
  const processingCount = documents.filter(
    d => d.status === 'pending' || d.status === 'processing'
  ).length

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault()
    dragDepthRef.current = 0
    setDragActive(false)
    startUpload(Array.from(e.dataTransfer.files))
  }

  return (
    <div
      className="relative flex min-h-0 flex-1 flex-col gap-4"
      onDragEnter={e => {
        e.preventDefault()
        dragDepthRef.current += 1
        setDragActive(true)
      }}
      onDragOver={e => e.preventDefault()}
      onDragLeave={e => {
        e.preventDefault()
        dragDepthRef.current = Math.max(0, dragDepthRef.current - 1)
        if (dragDepthRef.current === 0) setDragActive(false)
      }}
      onDrop={handleDrop}
    >
      <UploadDropzone supportedTypes={supportedTypes} onFiles={startUpload} className="shrink-0" />

      <div className="flex min-h-0 flex-1 flex-col gap-2">
        <div className="flex shrink-0 items-center justify-between">
          <h3 className="flex items-center gap-2 text-xs font-medium">
            Documents
            <span className="tabular-nums text-muted-foreground">{documents.length}</span>
            {processingCount > 0 && (
              <span className={cn('flex items-center gap-1', statusTextClass.processing)}>
                <Loader2
                  size={14}
                  strokeWidth={1.5}
                  className="motion-safe:animate-spin"
                  aria-hidden="true"
                />
                {processingCount} processing
              </span>
            )}
          </h3>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            className="h-6 px-2 text-xs"
            onClick={() => documentsQuery.refetch()}
            disabled={documentsQuery.isFetching}
          >
            <RefreshCw
              size={14}
              strokeWidth={1.5}
              className={documentsQuery.isFetching ? 'motion-safe:animate-spin' : undefined}
              aria-hidden="true"
            />
            Refresh
          </Button>
        </div>

        {documentsQuery.isLoading ? (
          <DocumentListSkeleton />
        ) : documentsQuery.isError ? (
          <QueryErrorState
            title="Failed to load documents"
            description={getErrorMessage(documentsQuery.error, 'Please try again')}
            onRetry={() => documentsQuery.refetch()}
          />
        ) : documents.length === 0 && uploads.length === 0 ? (
          <EmptyState
            icon={FileText}
            title="No documents yet"
            description="Drop files anywhere in this panel to add them to the knowledge base"
          />
        ) : (
          // Only the rows scroll — the dropzone and list header above stay pinned.
          <div className="min-h-0 flex-1 space-y-2 overflow-y-auto pb-6 pr-1">
            <AnimatePresence initial={false} mode="popLayout">
              {uploads.map(item => (
                <UploadRow
                  key={item.localId}
                  item={item}
                  onRetry={() => retryUpload(item.localId)}
                  onDismiss={() => dismissUpload(item.localId)}
                />
              ))}
              {documents.map(doc => (
                <DocumentRow
                  key={doc.id}
                  doc={doc}
                  onPreview={() => onPreview(doc.id)}
                  onRetry={() => onRetryDocument(doc.id)}
                  onDelete={() => onDeleteRequest(doc)}
                />
              ))}
            </AnimatePresence>
          </div>
        )}
      </div>

      {dragActive && (
        <div className="absolute -inset-2 z-10 flex items-center justify-center rounded-xl border-2 border-dashed border-primary bg-(--bg-elevated)/90 backdrop-blur-sm">
          <div className="pointer-events-none flex flex-col items-center gap-2 text-center">
            <div className="flex h-10 w-10 items-center justify-center rounded-full bg-fill-2 text-primary">
              <Upload size={16} strokeWidth={1.5} aria-hidden="true" />
            </div>
            <p className="text-sm font-medium">Drop files to upload</p>
          </div>
        </div>
      )}
    </div>
  )
}
