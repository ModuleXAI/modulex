import type { FileRecord, FolderRecord } from '@/types/files'
import type { FileUploadItem } from '@/hooks/use-file-uploads'

export interface FolderTreeRow {
  folder: FolderRecord
  depth: number
}

// ─── Workspace tree rows (folders + files interleaved, IDE-explorer order) ───

export type TreeRow =
  | { type: 'folder'; folder: FolderRecord; depth: number; expanded: boolean }
  | { type: 'file'; file: FileRecord; depth: number }
  | { type: 'upload'; item: FileUploadItem; depth: number }
  | { type: 'draft'; kind: 'file' | 'folder'; parentId: string | null; depth: number }

/** An unnamed node being created in place — no server id until it commits. */
export interface TreeDraft {
  kind: 'file' | 'folder'
  parentId: string | null
  /** Re-arms the input with the typed name after a rejected create. */
  initialName?: string
}

export const folderKey = (folderId: string | null): string => folderId ?? 'root'

/**
 * Flatten the workspace tree into virtualizable render order: per level,
 * subfolders first (sort_order then name), then that folder's uploads-in-
 * flight and files. Only EXPANDED folders contribute children; files come
 * from the org-wide index bucketed by folder, so expansion is pure UI state.
 * Orphan folders surface at the root, matching buildFolderTree.
 *
 * A draft pins to the TOP of its own section inside its parent (folder drafts
 * above the subfolders, file drafts above the files) so it never moves while
 * being typed into. It is derived here rather than cached — a background
 * refetch must not be able to drop the row the user is typing in.
 */
export function buildTreeRows(
  folders: FolderRecord[],
  expanded: ReadonlySet<string>,
  filesByFolder: ReadonlyMap<string, FileRecord[]>,
  uploads: FileUploadItem[],
  draft?: TreeDraft | null
): TreeRow[] {
  const idSet = new Set(folders.map(f => f.id))
  const byParent = new Map<string | null, FolderRecord[]>()
  for (const folder of folders) {
    const parent = folder.parent_id !== null && idSet.has(folder.parent_id) ? folder.parent_id : null
    const group = byParent.get(parent)
    if (group) group.push(folder)
    else byParent.set(parent, [folder])
  }
  for (const group of byParent.values()) {
    group.sort((a, b) => a.sort_order - b.sort_order || a.name.localeCompare(b.name))
  }

  const uploadsByFolder = new Map<string, FileUploadItem[]>()
  for (const item of uploads) {
    const key = folderKey(item.folderId)
    const group = uploadsByFolder.get(key)
    if (group) group.push(item)
    else uploadsByFolder.set(key, [item])
  }

  const rows: TreeRow[] = []
  const drainedUploadKeys = new Set<string>()

  const visitFiles = (folderId: string | null, depth: number) => {
    const key = folderKey(folderId)
    drainedUploadKeys.add(key)
    if (draft && draft.kind === 'file' && draft.parentId === folderId) {
      rows.push({ type: 'draft', kind: 'file', parentId: folderId, depth })
    }
    for (const item of uploadsByFolder.get(key) ?? []) {
      rows.push({ type: 'upload', item, depth })
    }
    for (const file of filesByFolder.get(key) ?? []) {
      rows.push({ type: 'file', file, depth })
    }
  }

  const visitFolders = (parentId: string | null, depth: number) => {
    if (draft && draft.kind === 'folder' && draft.parentId === parentId) {
      rows.push({ type: 'draft', kind: 'folder', parentId, depth })
    }
    for (const folder of byParent.get(parentId) ?? []) {
      const isExpanded = expanded.has(folder.id)
      rows.push({ type: 'folder', folder, depth, expanded: isExpanded })
      if (isExpanded) {
        visitFolders(folder.id, depth + 1)
        visitFiles(folder.id, depth + 1)
      }
    }
  }

  visitFolders(null, 0)
  visitFiles(null, 0)

  // An upload targeting a COLLAPSED folder would otherwise be unrenderable —
  // no progress, no error, no cancel. Surface those rows at the root so every
  // in-flight transfer stays visible and dismissible.
  for (const [key, items] of uploadsByFolder) {
    if (drainedUploadKeys.has(key)) continue
    for (const item of items) rows.push({ type: 'upload', item, depth: 0 })
  }

  return rows
}

/**
 * Flatten the folder list into depth-annotated render order (children under
 * parents, siblings by sort_order then name). Orphans — folders whose parent is
 * not in this scope's list — surface at the root rather than vanishing.
 */
export function buildFolderTree(folders: FolderRecord[]): FolderTreeRow[] {
  const byParent = new Map<string | null, FolderRecord[]>()
  for (const folder of folders) {
    const group = byParent.get(folder.parent_id)
    if (group) group.push(folder)
    else byParent.set(folder.parent_id, [folder])
  }
  for (const group of byParent.values()) {
    group.sort((a, b) => a.sort_order - b.sort_order || a.name.localeCompare(b.name))
  }

  const rows: FolderTreeRow[] = []
  const visited = new Set<string>()
  const visit = (parentId: string | null, depth: number) => {
    for (const folder of byParent.get(parentId) ?? []) {
      if (visited.has(folder.id)) continue
      visited.add(folder.id)
      rows.push({ folder, depth })
      visit(folder.id, depth + 1)
    }
  }
  visit(null, 0)

  for (const folder of folders) {
    if (!visited.has(folder.id)) {
      visited.add(folder.id)
      rows.push({ folder, depth: 0 })
      visit(folder.id, 1)
    }
  }

  return rows
}

/** The folder itself plus every descendant — the invalid target set for a re-parent. */
export function collectSubtreeIds(folders: FolderRecord[], rootId: string): Set<string> {
  const byParent = new Map<string, FolderRecord[]>()
  for (const folder of folders) {
    if (!folder.parent_id) continue
    const group = byParent.get(folder.parent_id)
    if (group) group.push(folder)
    else byParent.set(folder.parent_id, [folder])
  }

  const ids = new Set<string>([rootId])
  const stack = [rootId]
  while (stack.length > 0) {
    const id = stack.pop()!
    for (const child of byParent.get(id) ?? []) {
      if (!ids.has(child.id)) {
        ids.add(child.id)
        stack.push(child.id)
      }
    }
  }
  return ids
}
