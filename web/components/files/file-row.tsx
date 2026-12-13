'use client'

import * as React from 'react'
import { motion } from 'motion/react'
import {
  AlertCircle,
  ArchiveRestore,
  Download,
  FileUp,
  Folder,
  FolderInput,
  Loader2,
  MoreHorizontal,
  Pencil,
  RefreshCw,
  Trash2,
  X,
} from 'lucide-react'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { Button } from '@/components/ui/button'
import { Checkbox } from '@/components/ui/checkbox'
import { statusTextClass } from '@/lib/status-styles'
import { fileTypeIcon } from '@/components/knowledge/document-meta'
import { formatFileSize, formatRelativeTime } from '@/lib/format'
import { cn } from '@/lib/utils'
import type { FileUploadItem } from '@/hooks/use-file-uploads'
import type { FileRecord, FolderRecord } from '@/types/files'

const rowMotion = {
  layout: true,
  initial: { opacity: 0, y: -6 },
  animate: { opacity: 1, y: 0 },
  exit: { opacity: 0, scale: 0.98 },
  transition: { duration: 0.15, ease: [0.6, 0.6, 0, 1] as const },
}

function RowShell({
  ref,
  children,
  failed,
}: {
  // AnimatePresence mode="popLayout" measures the exiting node through a
  // forwarded ref; without it the "pop" degrades to a layout snap.
  ref?: React.Ref<HTMLDivElement>
  children: React.ReactNode
  failed?: boolean
}) {
  return (
    <motion.div
      ref={ref}
      {...rowMotion}
      className={cn(
        'group flex items-center gap-3 rounded-lg border p-3 transition-colors',
        failed
          ? 'border-(--status-danger-br) bg-(--status-danger-0)'
          : 'border-fill-2 bg-card'
      )}
    >
      {children}
    </motion.div>
  )
}

function FileIconChip({ fileName }: { fileName: string }) {
  const Icon = fileTypeIcon(fileName.split('.').pop() ?? '')
  return (
    <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-fill-3 text-muted-foreground">
      <Icon size={14} strokeWidth={1.5} aria-hidden="true" />
    </div>
  )
}

function MetaSeparator() {
  return <span aria-hidden="true">·</span>
}

export function FileUploadRow({
  ref,
  item,
  onRetry,
  onCancel,
  onDismiss,
}: {
  ref?: React.Ref<HTMLDivElement>
  item: FileUploadItem
  onRetry: () => void
  onCancel: () => void
  onDismiss: () => void
}) {
  const failed = item.status === 'failed'
  const pct = Math.round(item.progress * 100)

  return (
    <RowShell ref={ref} failed={failed}>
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
          <>
            <span className={cn('flex items-center gap-1.5 text-xs', statusTextClass.processing)}>
              <Loader2 size={14} strokeWidth={1.5} className="motion-safe:animate-spin" aria-hidden="true" />
              Uploading
            </span>
            <Button
              type="button"
              variant="ghost"
              aria-label={`Cancel upload of ${item.file.name}`}
              className="h-7 w-7 p-0"
              onClick={onCancel}
            >
              <X size={14} strokeWidth={1.5} aria-hidden="true" />
            </Button>
          </>
        )}
      </div>
    </RowShell>
  )
}

export function FileRow({
  ref,
  file,
  archived,
  canEdit,
  selected,
  onToggleSelected,
  onDownload,
  onRename,
  onReplace,
  onMove,
  onArchive,
  onRestore,
}: {
  ref?: React.Ref<HTMLDivElement>
  file: FileRecord
  archived: boolean
  canEdit: boolean
  selected: boolean
  onToggleSelected: (selected: boolean) => void
  onDownload: () => void
  onRename: () => void
  onReplace: () => void
  onMove: () => void
  onArchive: () => void
  onRestore: () => void
}) {
  const ext = file.original_name.includes('.')
    ? (file.original_name.split('.').pop() ?? '')
    : ''

  return (
    <RowShell ref={ref}>
      {canEdit && !archived && (
        <Checkbox
          checked={selected}
          onCheckedChange={checked => onToggleSelected(checked === true)}
          aria-label={`Select ${file.original_name}`}
        />
      )}
      <FileIconChip fileName={file.original_name} />

      <div className="min-w-0 flex-1">
        <p className="truncate font-mono text-xs font-medium">{file.original_name}</p>
        <div className="mt-0.5 flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-2xs text-muted-foreground">
          {ext && (
            <>
              <span className="font-mono uppercase">{ext}</span>
              <MetaSeparator />
            </>
          )}
          <span className="tabular-nums">{formatFileSize(file.size)}</span>
          <MetaSeparator />
          <span className="font-mono tabular-nums">
            {archived && file.deleted_at
              ? `archived ${formatRelativeTime(file.deleted_at)}`
              : formatRelativeTime(file.uploaded_at)}
          </span>
        </div>
      </div>

      <div className="flex shrink-0 items-center gap-2">
        <DropdownMenu>
          <DropdownMenuTrigger asChild onClick={e => e.stopPropagation()}>
            <Button
              type="button"
              variant="ghost"
              aria-label="File actions"
              className="h-7 w-7 p-0"
            >
              <MoreHorizontal size={14} strokeWidth={1.5} aria-hidden="true" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" onClick={e => e.stopPropagation()}>
            <DropdownMenuItem onClick={onDownload}>
              <Download className="mr-2" size={14} strokeWidth={1.5} aria-hidden="true" />
              Download
            </DropdownMenuItem>
            {canEdit && archived && (
              <DropdownMenuItem onClick={onRestore}>
                <ArchiveRestore className="mr-2" size={14} strokeWidth={1.5} aria-hidden="true" />
                Restore
              </DropdownMenuItem>
            )}
            {canEdit && !archived && (
              <>
                <DropdownMenuItem onClick={onRename}>
                  <Pencil className="mr-2" size={14} strokeWidth={1.5} aria-hidden="true" />
                  Rename
                </DropdownMenuItem>
                <DropdownMenuItem onClick={onReplace}>
                  <FileUp className="mr-2" size={14} strokeWidth={1.5} aria-hidden="true" />
                  Replace contents
                </DropdownMenuItem>
                <DropdownMenuItem onClick={onMove}>
                  <FolderInput className="mr-2" size={14} strokeWidth={1.5} aria-hidden="true" />
                  Move to…
                </DropdownMenuItem>
                <DropdownMenuItem
                  onClick={onArchive}
                  className="text-destructive focus:text-destructive"
                >
                  <Trash2 className="mr-2" size={14} strokeWidth={1.5} aria-hidden="true" />
                  Archive
                </DropdownMenuItem>
              </>
            )}
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    </RowShell>
  )
}

export function ArchivedFolderRow({
  folder,
  canEdit,
  pending,
  onRestore,
  ref,
}: {
  folder: FolderRecord
  canEdit: boolean
  pending: boolean
  onRestore: () => void
  ref?: React.Ref<HTMLDivElement>
}) {
  return (
    <RowShell ref={ref}>
      <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-fill-3 text-muted-foreground">
        <Folder size={14} strokeWidth={1.5} aria-hidden="true" />
      </div>

      <div className="min-w-0 flex-1">
        <p className="truncate text-xs font-medium">{folder.name}</p>
        <div className="mt-0.5 flex flex-wrap items-center gap-x-1.5 gap-y-0.5 text-2xs text-muted-foreground">
          <span className="truncate">{folder.path}</span>
          {folder.deleted_at && (
            <>
              <MetaSeparator />
              <span className="font-mono tabular-nums">
                archived {formatRelativeTime(folder.deleted_at)}
              </span>
            </>
          )}
        </div>
      </div>

      {canEdit && (
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="h-7 shrink-0 px-2 text-xs"
          onClick={onRestore}
          disabled={pending}
        >
          <ArchiveRestore size={14} strokeWidth={1.5} aria-hidden="true" />
          Restore
        </Button>
      )}
    </RowShell>
  )
}
