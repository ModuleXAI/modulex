'use client'

import * as React from 'react'
import { useMutation } from '@tanstack/react-query'
import { Archive, Database, MoreHorizontal, Trash2 } from 'lucide-react'
import { toast } from 'sonner'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { knowledgeBasesAPI } from '@/lib/api/knowledge-bases'
import { useInvalidateKnowledgeBases } from '@/hooks/use-knowledge-bases'
import { getErrorMessage } from '@/lib/utils/get-error-message'
import { statusBadgeClass } from '@/lib/status-styles'
import { KB_STATUS_KIND } from '@/components/knowledge/status'
import { cn } from '@/lib/utils'
import type { KnowledgeBase } from '@/types/knowledge-bases'

const numberFormat = new Intl.NumberFormat(undefined)

function Stat({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div>
      <p className="text-2xs font-medium uppercase tracking-wider text-(--text-tier-3)">
        {label}
      </p>
      <p className="mt-0.5 text-sm font-medium tabular-nums">{children}</p>
    </div>
  )
}

export function KBDetailHeader({
  kb,
  processing,
  onDeleted,
}: {
  kb: KnowledgeBase
  processing: boolean
  onDeleted: () => void
}) {
  const invalidate = useInvalidateKnowledgeBases()
  const [confirmDelete, setConfirmDelete] = React.useState(false)

  const archiveKB = useMutation({
    mutationFn: () => knowledgeBasesAPI.archive(kb.id),
    onSuccess: () => {
      toast.success('Knowledge base archived')
      invalidate()
    },
    onError: e => toast.error(getErrorMessage(e, 'Failed to archive knowledge base')),
  })

  const deleteKB = useMutation({
    mutationFn: () => knowledgeBasesAPI.delete(kb.id),
    onSuccess: () => {
      toast.success('Knowledge base deleted')
      invalidate()
      onDeleted()
    },
    onError: e => toast.error(getErrorMessage(e, 'Failed to delete knowledge base')),
  })

  // A healthy KB shows no badge (the ModelStatusBadge precedent: healthy renders
  // nothing); document-driven processing overrides the stored status.
  const displayStatus = processing ? 'processing' : kb.status
  const showBadge = displayStatus !== 'active'

  return (
    <div className="space-y-4">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <div className="flex min-w-0 items-center gap-2">
            <Database size={16} strokeWidth={1.5} className="shrink-0 text-primary" aria-hidden="true" />
            <h1 className="truncate text-sm font-medium">{kb.name}</h1>
            {showBadge && (
              <Badge className={cn('shrink-0 capitalize', statusBadgeClass[KB_STATUS_KIND[displayStatus]])}>
                {displayStatus}
              </Badge>
            )}
          </div>
          {kb.description && (
            <p className="mt-1 truncate text-xs text-muted-foreground">{kb.description}</p>
          )}
        </div>

        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button
              type="button"
              variant="ghost"
              aria-label="Knowledge base actions"
              className="h-7 w-7 shrink-0 p-0"
            >
              <MoreHorizontal size={14} strokeWidth={1.5} aria-hidden="true" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end">
            {kb.status !== 'archived' && (
              <DropdownMenuItem onClick={() => archiveKB.mutate()}>
                <Archive className="mr-2" size={14} strokeWidth={1.5} aria-hidden="true" />
                Archive
              </DropdownMenuItem>
            )}
            <DropdownMenuItem
              onClick={() => setConfirmDelete(true)}
              className="text-destructive focus:text-destructive"
            >
              <Trash2 className="mr-2" size={14} strokeWidth={1.5} aria-hidden="true" />
              Delete
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
      </div>

      <div className="flex flex-wrap items-end gap-x-8 gap-y-3">
        <Stat label="Documents">{numberFormat.format(kb.document_count)}</Stat>
        <Stat label="Chunks">{numberFormat.format(kb.total_chunks)}</Stat>
        <Stat label="Tokens">{numberFormat.format(kb.total_tokens)}</Stat>
        <div className="min-w-0">
          <p className="text-2xs font-medium uppercase tracking-wider text-(--text-tier-3)">
            Embedding
          </p>
          <p className="mt-0.5 flex items-baseline gap-1.5 text-sm">
            <span className="truncate font-mono text-xs font-medium">
              {kb.embedding_config?.model_id || 'default'}
            </span>
            {kb.embedding_config?.dimension ? (
              <span className="shrink-0 font-mono text-2xs text-muted-foreground">
                {kb.embedding_config.dimension}d
              </span>
            ) : null}
          </p>
        </div>
      </div>

      <AlertDialog open={confirmDelete} onOpenChange={setConfirmDelete}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete knowledge base?</AlertDialogTitle>
            <AlertDialogDescription>
              This permanently deletes <span className="font-medium">{kb.name}</span> with{' '}
              {numberFormat.format(kb.document_count)}{' '}
              {kb.document_count === 1 ? 'document' : 'documents'} and all indexed chunks.
              Workflows using this knowledge base will stop finding it.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
              onClick={() => deleteKB.mutate()}
            >
              Delete
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}
