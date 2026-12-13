'use client'

import * as React from 'react'
import { motion } from 'motion/react'
import { AlertCircle, Eye, Loader2, MoreHorizontal, RefreshCw, Trash2, X } from 'lucide-react'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { statusBadgeClass, statusTextClass } from '@/lib/status-styles'
import { DOC_STATUS_KIND } from '@/components/knowledge/status'
import { fileTypeIcon, formatFileSize, formatRelativeTime } from '@/components/knowledge/document-meta'
import { cn } from '@/lib/utils'
import type { UploadItem } from '@/hooks/use-document-uploads'
import type { KBDocument } from '@/types/knowledge-bases'

export type DocumentListEntry =
  | { kind: 'doc'; doc: KBDocument }
  | { kind: 'upload'; item: UploadItem }

const rowMotion = {
  layout: true,
  initial: { opacity: 0, y: -6 },
  animate: { opacity: 1, y: 0 },
  exit: { opacity: 0, scale: 0.98 },
  transition: { duration: 0.15, ease: [0.6, 0.6, 0, 1] as const },
}

function RowShell({
  children,
  failed,
  interactive,
  onOpen,
  label,
}: {
  children: React.ReactNode
  failed?: boolean
  interactive?: boolean
  onOpen?: () => void
  label?: string
}) {
  return (
    <motion.div
      {...rowMotion}
      role={interactive ? 'button' : undefined}
      tabIndex={interactive ? 0 : undefined}
      aria-label={label}
      onClick={interactive ? onOpen : undefined}
      onKeyDown={
        interactive
          ? e => {
              if (e.key === 'Enter' || e.key === ' ') {
                e.preventDefault()
                onOpen?.()
              }
            }
          : undefined
      }
      className={cn(
        'group flex items-center gap-3 rounded-lg border p-3 transition-colors',
        failed
          ? 'border-(--status-danger-br) bg-(--status-danger-0)'
          : 'border-fill-2 bg-card',
        interactive &&
          'cursor-pointer hover:bg-fill-2 focus:outline-none focus-visible:shadow-focus'
      )}
    >
      {children}
    </motion.div>
  )
}

function FileIconChip({ fileName, fileType }: { fileName?: string; fileType?: string }) {
  const ext = fileType ?? fileName?.split('.').pop() ?? ''
  const Icon = fileTypeIcon(ext)
  return (
    <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-fill-3 text-muted-foreground">
      <Icon size={14} strokeWidth={1.5} aria-hidden="true" />
    </div>
  )
}

function MetaSeparator() {
  return <span aria-hidden="true">·</span>
}

export function UploadRow({
  item,
  onRetry,
  onDismiss,
}: {
  item: UploadItem
  onRetry: () => void
  onDismiss: () => void
}) {
  const failed = item.status === 'failed'
  const pct = Math.round(item.progress * 100)

  return (
    <RowShell failed={failed}>
      <FileIconChip fileName={item.file.name} />

      <div className="min-w-0 flex-1">
        <p className="truncate font-mono text-xs font-medium">{item.file.name}</p>

        {failed ? (
          <div className={cn('mt-1 flex items-center gap-1 text-xs', statusTextClass.error)}>
            <AlertCircle size={14} strokeWidth={1.5} className="shrink-0" aria-hidden="true" />
            <span className="truncate">{item.error ?? 'Upload failed'}</span>
          </div>
        ) : (
          <div className="mt-1.5 flex items-center gap-2">
            <div className="h-1 flex-1 overflow-hidden rounded-full bg-fill-2">
              <div
                className="h-full rounded-full bg-primary transition-[width] duration-fast"
                style={{ width: `${pct}%` }}
              />
            </div>
            <span className="shrink-0 font-mono text-2xs tabular-nums text-muted-foreground">
              {item.progress >= 1 ? 'Finishing…' : `${pct}%`}
            </span>
          </div>
        )}
      </div>

      <div className="flex shrink-0 items-center gap-1">
        {failed ? (
          <>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="h-7 px-2 text-xs"
              onClick={onRetry}
            >
              <RefreshCw size={14} strokeWidth={1.5} aria-hidden="true" />
              Retry
            </Button>
            <Button
              type="button"
              variant="ghost"
              aria-label={`Dismiss ${item.file.name}`}
              className="h-7 w-7 p-0"
              onClick={onDismiss}
            >
              <X size={14} strokeWidth={1.5} aria-hidden="true" />
            </Button>
          </>
        ) : (
          <span className={cn('flex items-center gap-1.5 text-xs', statusTextClass.processing)}>
            <Loader2 size={14} strokeWidth={1.5} className="motion-safe:animate-spin" aria-hidden="true" />
            Uploading
          </span>
        )}
      </div>
    </RowShell>
  )
}

export function DocumentRow({
  doc,
  onPreview,
  onRetry,
  onDelete,
}: {
  doc: KBDocument
  onPreview: () => void
  onRetry: () => void
  onDelete: () => void
}) {
  const processing = doc.status === 'pending' || doc.status === 'processing'
  const failed = doc.status === 'failed'

  return (
    <RowShell interactive failed={failed} onOpen={onPreview} label={`Open document ${doc.filename}`}>
      <FileIconChip fileType={doc.file_type} />

      <div className="min-w-0 flex-1">
        <p className="truncate font-mono text-xs font-medium">{doc.filename}</p>
        <div className="mt-0.5 flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-2xs text-muted-foreground">
          <span className="font-mono uppercase">{doc.file_type}</span>
          <MetaSeparator />
          <span className="tabular-nums">{formatFileSize(doc.file_size_bytes)}</span>
          {doc.chunk_count > 0 && (
            <>
              <MetaSeparator />
              <span className="tabular-nums">{doc.chunk_count} chunks</span>
            </>
          )}
          <MetaSeparator />
          <span className="font-mono tabular-nums">{formatRelativeTime(doc.created_at)}</span>
        </div>
        {failed && doc.error_message && (
          <div className={cn('mt-1 flex items-center gap-1 text-xs', statusTextClass.error)}>
            <AlertCircle size={14} strokeWidth={1.5} className="shrink-0" aria-hidden="true" />
            <span className="truncate">{doc.error_message}</span>
          </div>
        )}
      </div>

      <div className="flex shrink-0 items-center gap-2">
        {processing && (
          <Badge className={cn('gap-1', statusBadgeClass[DOC_STATUS_KIND[doc.status]])}>
            <Loader2 size={10} strokeWidth={1.5} className="motion-safe:animate-spin" aria-hidden="true" />
            {doc.status === 'pending' ? 'Queued' : 'Processing'}
          </Badge>
        )}
        {failed && (
          <Badge className={statusBadgeClass.error}>Failed</Badge>
        )}

        <DropdownMenu>
          <DropdownMenuTrigger asChild onClick={e => e.stopPropagation()}>
            <Button
              type="button"
              variant="ghost"
              aria-label="Document actions"
              className="h-7 w-7 p-0"
            >
              <MoreHorizontal size={14} strokeWidth={1.5} aria-hidden="true" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" onClick={e => e.stopPropagation()}>
            <DropdownMenuItem onClick={onPreview}>
              <Eye className="mr-2" size={14} strokeWidth={1.5} aria-hidden="true" />
              Preview
            </DropdownMenuItem>
            {failed && (
              <DropdownMenuItem onClick={onRetry}>
                <RefreshCw className="mr-2" size={14} strokeWidth={1.5} aria-hidden="true" />
                Retry
              </DropdownMenuItem>
            )}
            <DropdownMenuItem onClick={onDelete} className="text-destructive focus:text-destructive">
              <Trash2 className="mr-2" size={14} strokeWidth={1.5} aria-hidden="true" />
              Delete
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    </RowShell>
  )
}
