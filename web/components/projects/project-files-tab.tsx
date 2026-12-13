'use client'

import * as React from 'react'
import { File, Folder, Lock } from 'lucide-react'

import { Skeleton } from '@/components/ui/skeleton'
import { useFileFolders, useFilesIndex } from '@/hooks/use-files'
import { cn } from '@/lib/utils'
import type { FileRecord, FolderRecord } from '@/types/files'
import type { ProjectDetail } from '@/types/projects'

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

type Row =
  | { type: 'folder'; folder: FolderRecord; depth: number }
  | { type: 'file'; file: FileRecord; depth: number }

/**
 * Flatten the project's own Files subtree into render order, folders before
 * files at each level. Fully expanded: the subtree is small and read-only, so
 * collapse state would be UI without a purpose.
 */
function buildRows(
  root: FolderRecord,
  folders: FolderRecord[],
  filesByFolder: Map<string, FileRecord[]>
): Row[] {
  const childrenByParent = new Map<string, FolderRecord[]>()
  for (const folder of folders) {
    if (!folder.parent_id) continue
    const group = childrenByParent.get(folder.parent_id)
    if (group) group.push(folder)
    else childrenByParent.set(folder.parent_id, [folder])
  }

  const rows: Row[] = []
  const visit = (folder: FolderRecord, depth: number) => {
    const children = (childrenByParent.get(folder.id) ?? []).sort(
      (a, b) => a.sort_order - b.sort_order || a.name.localeCompare(b.name)
    )
    for (const child of children) {
      rows.push({ type: 'folder', folder: child, depth })
      visit(child, depth + 1)
    }
    for (const file of filesByFolder.get(folder.id) ?? []) {
      rows.push({ type: 'file', file, depth })
    }
  }

  visit(root, 0)
  return rows
}

/**
 * The `projects/{slug}/` subtree of org Files, rendered read-only.
 *
 * This subtree is ModuleX-created and locked: no create, rename, move or delete
 * affordances are offered. Server-side enforcement of the lock is still pending,
 * so hiding the affordances — rather than relying on the API to reject the
 * write — is what actually keeps the lock intact today.
 */
export function ProjectFilesTab({ project }: { project: ProjectDetail }) {
  const foldersQuery = useFileFolders('active')
  const { files, isLoading: filesLoading } = useFilesIndex()

  const rootPath = `projects/${project.slug}`
  // The `?? []` fallback would be a fresh array identity every render, so the
  // memos below are keyed off the query data itself.
  const folders = foldersQuery.data
  const root = folders?.find(folder => folder.path === rootPath) ?? null

  const subtreeFolders = React.useMemo(
    () =>
      (folders ?? []).filter(
        folder => folder.path === rootPath || folder.path.startsWith(`${rootPath}/`)
      ),
    [folders, rootPath]
  )

  const rows = React.useMemo(() => {
    if (!root) return []
    const subtreeIds = new Set(subtreeFolders.map(folder => folder.id))
    const filesByFolder = new Map<string, FileRecord[]>()
    for (const file of files) {
      if (!file.folder_id || !subtreeIds.has(file.folder_id)) continue
      const group = filesByFolder.get(file.folder_id)
      if (group) group.push(file)
      else filesByFolder.set(file.folder_id, [file])
    }
    for (const group of filesByFolder.values()) {
      group.sort((a, b) => a.original_name.localeCompare(b.original_name))
    }
    return buildRows(root, subtreeFolders, filesByFolder)
  }, [root, subtreeFolders, files])

  const loading = foldersQuery.isLoading || filesLoading

  return (
    <div className="space-y-3">
      <div className="flex items-start gap-2 rounded-lg bg-fill-3 p-3">
        <Lock
          size={14}
          strokeWidth={1.5}
          aria-hidden="true"
          className="mt-0.5 shrink-0 text-(--text-secondary)"
        />
        <p className="text-xs text-(--text-secondary)">
          <span className="font-mono">{rootPath}/</span> is managed by ModuleX. Its contents are
          read-only here — create, rename, move and delete are disabled.
        </p>
      </div>

      {loading ? (
        <Skeleton className="h-40 w-full rounded-xl" />
      ) : !root ? (
        <div className="rounded-xl border border-dashed border-fill-2 p-8 text-center">
          <Folder
            size={16}
            strokeWidth={1.5}
            aria-hidden="true"
            className="mx-auto mb-2 text-(--text-secondary)"
          />
          <p className="text-sm font-medium">No files yet</p>
          <p className="mx-auto mt-1 max-w-md text-xs text-(--text-secondary)">
            This project&apos;s folder is created the first time it writes a file.
          </p>
        </div>
      ) : rows.length === 0 ? (
        <div className="rounded-xl border border-dashed border-fill-2 p-8 text-center">
          <p className="text-sm font-medium">This folder is empty</p>
        </div>
      ) : (
        <ul
          aria-label={`Files under ${rootPath}`}
          className="divide-y divide-fill-2 overflow-hidden rounded-xl border border-fill-2 bg-card"
        >
          {rows.map(row => {
            const key = row.type === 'folder' ? `folder-${row.folder.id}` : `file-${row.file.id}`
            const Icon = row.type === 'folder' ? Folder : File
            return (
              <li
                key={key}
                className={cn('flex items-center gap-2 px-3 py-2 text-sm')}
                style={{ paddingLeft: 12 + row.depth * 16 }}
              >
                <Icon
                  size={14}
                  strokeWidth={1.5}
                  aria-hidden="true"
                  className="shrink-0 text-(--text-secondary)"
                />
                <span className="min-w-0 flex-1 truncate">
                  {row.type === 'folder' ? row.folder.name : row.file.original_name}
                </span>
                {row.type === 'file' && (
                  <span className="shrink-0 font-mono text-xs text-(--text-tier-3)">
                    {formatSize(row.file.size)}
                  </span>
                )}
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}
