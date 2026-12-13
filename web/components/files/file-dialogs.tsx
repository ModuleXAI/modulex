'use client'

import * as React from 'react'
import { Files, Folder, Loader2 } from 'lucide-react'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import { buildFolderTree } from '@/components/files/folder-tree'
import { cn } from '@/lib/utils'
import type { FolderRecord } from '@/types/files'

export function MoveDialog({
  open,
  onOpenChange,
  title,
  folders,
  disabledIds,
  pending,
  onSubmit,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  title: string
  folders: FolderRecord[]
  /** Invalid targets (a folder's own subtree when re-parenting). */
  disabledIds?: Set<string>
  pending: boolean
  onSubmit: (targetFolderId: string | null) => void
}) {
  const [target, setTarget] = React.useState<string | null>(null)

  React.useEffect(() => {
    if (open) setTarget(null)
  }, [open])

  const rows = React.useMemo(() => buildFolderTree(folders), [folders])

  const targetRow = (selected: boolean, disabled?: boolean) =>
    cn(
      'flex w-full items-center gap-2 rounded-sm px-2 py-1.5 text-left text-sm transition-colors focus:outline-none focus-visible:shadow-focus',
      selected ? 'bg-fill-1' : 'hover:bg-fill-2',
      disabled && 'pointer-events-none opacity-50'
    )

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-sm">
        <DialogHeader>
          <DialogTitle>{title}</DialogTitle>
          <DialogDescription>Choose a destination folder.</DialogDescription>
        </DialogHeader>
        <div className="max-h-64 overflow-y-auto rounded-lg border border-fill-2 p-1">
          <button
            type="button"
            className={targetRow(target === null)}
            onClick={() => setTarget(null)}
          >
            <Files size={14} strokeWidth={1.5} className="shrink-0 text-muted-foreground" aria-hidden="true" />
            <span className="truncate">All files</span>
          </button>
          {rows.map(({ folder, depth }) => {
            const disabled = disabledIds?.has(folder.id) ?? false
            return (
              <button
                key={folder.id}
                type="button"
                disabled={disabled}
                className={targetRow(target === folder.id, disabled)}
                style={{ paddingLeft: `${8 + (depth + 1) * 14}px` }}
                onClick={() => setTarget(folder.id)}
              >
                <Folder size={14} strokeWidth={1.5} className="shrink-0 text-muted-foreground" aria-hidden="true" />
                <span className="truncate">{folder.name}</span>
              </button>
            )
          })}
        </div>
        <DialogFooter>
          <Button type="button" variant="ghost" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button type="button" disabled={pending} onClick={() => onSubmit(target)}>
            {pending && (
              <Loader2 size={14} strokeWidth={1.5} className="motion-safe:animate-spin" aria-hidden="true" />
            )}
            Move
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
