'use client'

import * as React from 'react'
import { AnimatePresence } from 'motion/react'
import { Archive, RefreshCw } from 'lucide-react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { EmptyState } from '@/components/ui/empty-state'
import { QueryErrorState } from '@/components/ui/query-error-state'
import { Skeleton } from '@/components/ui/skeleton'
import { ArchivedFolderRow, FileRow } from '@/components/files/file-row'
import { useFilesWorkspace } from '@/components/files/files-workspace-provider'
import {
  FILES_PAGE_SIZE,
  useFileFolders,
  useFilesList,
  useRestoreFile,
  useRestoreFolder,
} from '@/hooks/use-files'
import { track } from '@/lib/analytics'
import { getErrorMessage } from '@/lib/utils/get-error-message'

/**
 * The archive as a compact dialog rather than a view swap — it is a restore-only
 * recycle bin (deliberately flat, Phase B model), reached from the panel footer.
 * The body is a separate component so its two queries only run while the dialog
 * is open; Radix mounts DialogContent on demand.
 */
export function ArchivedDialog({
  open,
  onOpenChange,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Archived</DialogTitle>
          <DialogDescription>
            Archived files and folders, restorable at any time.
          </DialogDescription>
        </DialogHeader>
        <ArchivedList />
      </DialogContent>
    </Dialog>
  )
}

function ArchivedListSkeleton() {
  return (
    <div className="space-y-2">
      {[...Array(3)].map((_, i) => (
        <div key={i} className="flex items-center gap-3 rounded-lg border border-fill-2 p-3">
          <Skeleton className="h-8 w-8 rounded-lg" />
          <div className="flex-1 space-y-1.5">
            <Skeleton className="h-3.5 w-48" />
            <Skeleton className="h-2.5 w-32" />
          </div>
          <Skeleton className="h-7 w-7 rounded-md" />
        </div>
      ))}
    </div>
  )
}

function ArchivedList() {
  const { canEdit, downloadFile, onMutationError } = useFilesWorkspace()
  const [page, setPage] = React.useState(1)
  const listQuery = useFilesList('archived', null, page)
  const archivedFoldersQuery = useFileFolders('archived', true)
  const restoreFile = useRestoreFile()
  const restoreFolder = useRestoreFolder()

  const files = listQuery.data?.items ?? []
  const total = listQuery.data?.total ?? 0
  const archivedFolders = archivedFoldersQuery.data ?? []
  const maxPage = Math.max(1, Math.ceil(total / FILES_PAGE_SIZE))

  React.useEffect(() => {
    if (!listQuery.isFetching && page > maxPage) setPage(maxPage)
  }, [page, maxPage, listQuery.isFetching])

  const isEmpty = files.length === 0 && archivedFolders.length === 0

  return (
    <div className="flex min-h-0 flex-col gap-2">
      <div className="flex shrink-0 items-center justify-between">
        <span className="text-xs text-muted-foreground">
          <span className="tabular-nums">{total + archivedFolders.length}</span> item
          {total + archivedFolders.length === 1 ? '' : 's'}
        </span>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="h-6 px-2 text-xs"
          onClick={() => {
            listQuery.refetch()
            archivedFoldersQuery.refetch()
          }}
          disabled={listQuery.isFetching}
        >
          <RefreshCw
            size={14}
            strokeWidth={1.5}
            className={listQuery.isFetching ? 'motion-safe:animate-spin' : undefined}
            aria-hidden="true"
          />
          Refresh
        </Button>
      </div>

      {listQuery.isLoading ? (
        <ArchivedListSkeleton />
      ) : listQuery.isError ? (
        <QueryErrorState
          title="Failed to load archive"
          description={getErrorMessage(listQuery.error, 'Please try again')}
          onRetry={() => listQuery.refetch()}
        />
      ) : isEmpty ? (
        <EmptyState
          icon={Archive}
          title="Archive is empty"
          description="Archived files and folders appear here and can be restored"
        />
      ) : (
        <div className="max-h-[45vh] min-h-0 space-y-2 overflow-y-auto pr-1">
          <AnimatePresence initial={false} mode="popLayout">
            {archivedFolders.map(folder => (
              <ArchivedFolderRow
                key={folder.id}
                folder={folder}
                canEdit={canEdit}
                pending={restoreFolder.isPending}
                onRestore={() =>
                  restoreFolder.mutate(folder.id, {
                    onSuccess: () => toast.success('Folder restored'),
                    onError: onMutationError('Failed to restore folder'),
                  })
                }
              />
            ))}
            {files.map(file => (
              <FileRow
                key={file.id}
                file={file}
                archived
                canEdit={canEdit}
                selected={false}
                onToggleSelected={() => {}}
                onDownload={() => downloadFile(file.id, file.original_name)}
                onRename={() => {}}
                onReplace={() => {}}
                onMove={() => {}}
                onArchive={() => {}}
                onRestore={() =>
                  restoreFile.mutate(file.id, {
                    onSuccess: () => {
                      track('file_restored')
                      toast.success('File restored')
                    },
                    onError: onMutationError('Failed to restore file'),
                  })
                }
              />
            ))}
          </AnimatePresence>
        </div>
      )}

      {total > FILES_PAGE_SIZE && (
        <div className="flex shrink-0 items-center justify-between text-xs text-muted-foreground">
          <span className="tabular-nums">
            {(page - 1) * FILES_PAGE_SIZE + 1}–{Math.min(page * FILES_PAGE_SIZE, total)} of {total}
          </span>
          <div className="flex items-center gap-1">
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="h-6 px-2 text-xs"
              disabled={page <= 1 || listQuery.isFetching}
              onClick={() => setPage(p => Math.max(1, p - 1))}
            >
              Prev
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="h-6 px-2 text-xs"
              disabled={page >= maxPage || listQuery.isFetching}
              onClick={() => setPage(p => Math.min(maxPage, p + 1))}
            >
              Next
            </Button>
          </div>
        </div>
      )}
    </div>
  )
}
