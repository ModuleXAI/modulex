'use client'

import * as React from 'react'
import { motion } from 'motion/react'
import remarkGfm from 'remark-gfm'
import { AlertCircle, Loader2, RefreshCw, Trash2, X } from 'lucide-react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { MemoizedReactMarkdown } from '@/components/ui/markdown'
import { SegmentedControl } from '@/components/ui/segmented-control'
import { Skeleton } from '@/components/ui/skeleton'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { statusBadgeClass, statusTextClass } from '@/lib/status-styles'
import { DOC_STATUS_KIND } from '@/components/knowledge/status'
import { fileTypeIcon, formatFileSize } from '@/components/knowledge/document-meta'
import { useDocumentChunks } from '@/hooks/use-kb-documents'
import { cn } from '@/lib/utils'
import type { DocumentChunk, KBDocument } from '@/types/knowledge-bases'

const numberFormat = new Intl.NumberFormat(undefined)

/** File types whose chunk text IS the original source (renderable as such). */
const SOURCE_PRESERVING_TYPES = new Set(['md', 'json', 'csv', 'txt'])

function Meta({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <p className="text-2xs font-medium uppercase tracking-wider text-(--text-tier-3)">
        {label}
      </p>
      <div className="mt-0.5 truncate text-xs font-medium">{children}</div>
    </div>
  )
}

function MarkdownPreview({ text }: { text: string }) {
  return (
    <MemoizedReactMarkdown className="prose max-w-none text-sm" remarkPlugins={[remarkGfm]}>
      {text}
    </MemoizedReactMarkdown>
  )
}

function JsonPreview({ text }: { text: string }) {
  const pretty = React.useMemo(() => {
    try {
      return JSON.stringify(JSON.parse(text), null, 2)
    } catch {
      return null
    }
  }, [text])
  return (
    <pre className="whitespace-pre-wrap font-mono text-xs leading-relaxed text-(--text-secondary)">
      {pretty ?? text}
    </pre>
  )
}

const CSV_PREVIEW_ROW_CAP = 100

function CsvPreview({ text }: { text: string }) {
  const rows = React.useMemo(
    () =>
      text
        .split(/\r?\n/)
        .filter(line => line.trim() !== '')
        .map(line => line.split(',')),
    [text]
  )
  if (rows.length === 0) return <PlainTextPreview text={text} />
  const [header, ...body] = rows
  const capped = body.slice(0, CSV_PREVIEW_ROW_CAP)

  return (
    <div className="space-y-2">
      <div className="overflow-x-auto rounded-lg border border-fill-2">
        <Table className="text-xs">
          <TableHeader>
            <TableRow className="border-fill-2 hover:bg-transparent">
              {header.map((cell, i) => (
                <TableHead key={i} className="h-8 whitespace-nowrap px-3 text-xs">
                  {cell}
                </TableHead>
              ))}
            </TableRow>
          </TableHeader>
          <TableBody>
            {capped.map((row, i) => (
              <TableRow key={i} className="border-fill-2 hover:bg-fill-3">
                {row.map((cell, j) => (
                  <TableCell key={j} className="whitespace-nowrap px-3 py-1.5 font-mono text-xs">
                    {cell}
                  </TableCell>
                ))}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
      {body.length > CSV_PREVIEW_ROW_CAP && (
        <p className="text-2xs text-(--text-tier-3)">
          Showing first {CSV_PREVIEW_ROW_CAP} of {body.length} loaded rows
        </p>
      )}
    </div>
  )
}

function PlainTextPreview({ text }: { text: string }) {
  return (
    <p className="max-w-prose whitespace-pre-wrap text-sm leading-relaxed text-(--text-secondary)">
      {text}
    </p>
  )
}

function RenderedPreview({ fileType, text }: { fileType: string; text: string }) {
  switch (fileType.toLowerCase()) {
    case 'md':
      return <MarkdownPreview text={text} />
    case 'json':
      return <JsonPreview text={text} />
    case 'csv':
      return <CsvPreview text={text} />
    default:
      return <PlainTextPreview text={text} />
  }
}

function ChunkList({ chunks }: { chunks: DocumentChunk[] }) {
  return (
    <div className="space-y-4">
      {chunks.map(chunk => (
        <div key={chunk.id} className="space-y-1.5">
          <p className="font-mono text-2xs uppercase tracking-wider text-(--text-tier-3)">
            Chunk {chunk.chunk_index}
            {chunk.token_count ? ` · ${chunk.token_count} tok` : ''}
          </p>
          <p className="whitespace-pre-wrap rounded-md bg-fill-3 p-2.5 font-mono text-xs leading-relaxed text-(--text-secondary)">
            {chunk.content}
          </p>
        </div>
      ))}
    </div>
  )
}

function PreviewSkeleton() {
  return (
    <div className="space-y-2.5">
      {[...Array(8)].map((_, i) => (
        <Skeleton key={i} className={cn('h-3.5', i % 3 === 2 ? 'w-3/5' : 'w-full')} />
      ))}
    </div>
  )
}

export function DocumentPreviewPanel({
  kbId,
  doc,
  onClose,
  onRetry,
  onDelete,
  className,
}: {
  kbId: string
  doc: KBDocument
  onClose: () => void
  onRetry: (docId: string) => void
  onDelete: (doc: KBDocument) => void
  className?: string
}) {
  const [mode, setMode] = React.useState<'preview' | 'chunks'>('preview')
  const chunksQuery = useDocumentChunks(kbId, doc.id, doc.status === 'completed')
  const chunks = React.useMemo(
    () => chunksQuery.data?.pages.flatMap(p => p.chunks ?? []) ?? [],
    [chunksQuery.data]
  )
  const joinedText = React.useMemo(
    () => chunks.map(c => c.content).join('\n\n'),
    [chunks]
  )

  const Icon = fileTypeIcon(doc.file_type)
  const processing = doc.status === 'pending' || doc.status === 'processing'
  const extractedOnly = !SOURCE_PRESERVING_TYPES.has(doc.file_type.toLowerCase())

  return (
    <motion.aside
      initial={{ x: 32, opacity: 0 }}
      animate={{ x: 0, opacity: 1 }}
      exit={{ x: 32, opacity: 0 }}
      transition={{ duration: 0.2, ease: [0.6, 0.6, 0, 1] }}
      aria-label={`Preview of ${doc.filename}`}
      className={cn(
        'flex min-h-0 flex-col overflow-hidden rounded-lg border border-fill-2 bg-card',
        className
      )}
    >
      {/* Header: identity + actions */}
      <div className="flex shrink-0 items-center gap-2 border-b border-fill-2 p-3">
        <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-fill-3 text-muted-foreground">
          <Icon size={14} strokeWidth={1.5} aria-hidden="true" />
        </span>
        <span className="min-w-0 flex-1 truncate font-mono text-xs font-medium" title={doc.filename}>
          {doc.filename}
        </span>
        <Badge
          className={cn('shrink-0 gap-1 capitalize', statusBadgeClass[DOC_STATUS_KIND[doc.status]])}
        >
          {processing && (
            <Loader2 size={10} strokeWidth={1.5} className="motion-safe:animate-spin" aria-hidden="true" />
          )}
          {doc.status}
        </Badge>
        <Button
          type="button"
          variant="ghost"
          aria-label={`Delete ${doc.filename}`}
          className="h-7 w-7 shrink-0 p-0 text-muted-foreground hover:text-destructive"
          onClick={() => onDelete(doc)}
        >
          <Trash2 size={14} strokeWidth={1.5} aria-hidden="true" />
        </Button>
        <Button
          type="button"
          variant="ghost"
          aria-label="Close preview"
          className="h-7 w-7 shrink-0 p-0"
          onClick={onClose}
        >
          <X size={14} strokeWidth={1.5} aria-hidden="true" />
        </Button>
      </div>

      {/* Metadata above the preview area */}
      <div className="grid shrink-0 grid-cols-3 gap-x-4 gap-y-2 border-b border-fill-2 p-3 sm:grid-cols-5">
        <Meta label="Type">
          <span className="font-mono uppercase">{doc.file_type}</span>
        </Meta>
        <Meta label="Size">{formatFileSize(doc.file_size_bytes)}</Meta>
        <Meta label="Chunks">
          <span className="tabular-nums">{doc.chunk_count}</span>
        </Meta>
        <Meta label="Tokens">
          <span className="tabular-nums">
            {doc.token_count != null ? numberFormat.format(doc.token_count) : '—'}
          </span>
        </Meta>
        <Meta label="Created">
          <span className="font-mono tabular-nums">
            {new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' }).format(
              new Date(doc.created_at)
            )}
          </span>
        </Meta>
      </div>

      {doc.status === 'failed' && (
        <div className="mx-3 mt-3 shrink-0 rounded-lg border border-(--status-danger-br) bg-(--status-danger-0) p-3">
          <div className={cn('flex items-center gap-2', statusTextClass.error)}>
            <AlertCircle size={14} strokeWidth={1.5} aria-hidden="true" />
            <p className="text-xs font-medium">Processing failed</p>
          </div>
          {doc.error_message && (
            <p className="mt-1 font-mono text-xs text-(--status-danger-1)/80">{doc.error_message}</p>
          )}
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="mt-2 h-7 text-xs"
            onClick={() => onRetry(doc.id)}
          >
            <RefreshCw size={14} strokeWidth={1.5} aria-hidden="true" />
            Retry processing
          </Button>
        </div>
      )}

      {doc.status === 'completed' && (
        <div className="flex shrink-0 items-center justify-between gap-2 px-3 pt-3">
          <SegmentedControl
            size="sm"
            aria-label="Preview mode"
            value={mode}
            onValueChange={v => setMode(v as 'preview' | 'chunks')}
            options={[
              { value: 'preview', label: 'Preview' },
              { value: 'chunks', label: 'Chunks' },
            ]}
          />
          {mode === 'preview' && extractedOnly && (
            <span className="text-2xs text-(--text-tier-3)">Rendered from extracted text</span>
          )}
        </div>
      )}

      {/* Preview area */}
      <div className="min-h-0 flex-1 overflow-y-auto p-3">
        {processing ? (
          <div className="flex items-center gap-2 rounded-lg bg-fill-3 p-3 text-xs text-muted-foreground">
            <Loader2
              size={14}
              strokeWidth={1.5}
              className={cn('motion-safe:animate-spin', statusTextClass.processing)}
              aria-hidden="true"
            />
            Content will be available once processing finishes
          </div>
        ) : doc.status === 'failed' ? null : chunksQuery.isLoading ? (
          <PreviewSkeleton />
        ) : chunksQuery.isError ? (
          <div className={cn('flex items-center gap-2 text-xs', statusTextClass.error)}>
            <AlertCircle size={14} strokeWidth={1.5} aria-hidden="true" />
            Failed to load content
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="h-6 px-2 text-xs"
              onClick={() => chunksQuery.refetch()}
            >
              Try again
            </Button>
          </div>
        ) : chunks.length === 0 ? (
          <p className="text-xs text-muted-foreground">No indexed content</p>
        ) : (
          <div className="space-y-3">
            {mode === 'preview' ? (
              <RenderedPreview fileType={doc.file_type} text={joinedText} />
            ) : (
              <ChunkList chunks={chunks} />
            )}

            {chunksQuery.hasNextPage && (
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="h-7 w-full text-xs"
                onClick={() => chunksQuery.fetchNextPage()}
                disabled={chunksQuery.isFetchingNextPage}
              >
                {chunksQuery.isFetchingNextPage && (
                  <Loader2
                    size={14}
                    strokeWidth={1.5}
                    className="motion-safe:animate-spin"
                    aria-hidden="true"
                  />
                )}
                Load more
              </Button>
            )}
          </div>
        )}
      </div>
    </motion.aside>
  )
}
