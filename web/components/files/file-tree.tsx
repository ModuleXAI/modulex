// Modified for the self-hosted version of ModuleX.
'use client'

import * as React from 'react'
import { useVirtualizer } from '@tanstack/react-virtual'
import { toast } from 'sonner'
import {
  ChevronRight,
  Download,
  FilePlus,
  Folder,
  FolderInput,
  FolderPlus,
  Loader2,
  MoreHorizontal,
  Pencil,
  Trash2,
  X,
} from 'lucide-react'

import {
  ContextMenu,
  ContextMenuContent,
  ContextMenuItem,
  ContextMenuSeparator,
  ContextMenuTrigger,
} from '@/components/ui/context-menu'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { fileTypeIcon } from '@/components/knowledge/document-meta'
import {
  buildTreeRows,
  collectSubtreeIds,
  folderKey,
  type TreeDraft,
  type TreeRow,
} from '@/components/files/folder-tree'
import { isPendingId, useFileFolders, useFilesIndex, useMoveFiles, useRenameFile, useRenameFolder, useReparentFolder } from '@/hooks/use-files'
import { fileExtension } from '@/lib/files/file-kinds'
import { fileNameError } from '@/lib/files/file-names'
import { isWorkspaceLimitError } from '@/lib/api/limit-error'
import { handleWorkspaceLimit } from '@/lib/limits/notice'
import { getErrorMessage } from '@/lib/utils/get-error-message'
import { track } from '@/lib/analytics'
import { cn } from '@/lib/utils'
import type { FileUploadItem } from '@/hooks/use-file-uploads'
import type { FileRecord, FolderRecord } from '@/types/files'

const INTERNAL_MIME = 'application/x-modulex-files'
const ROW_HEIGHT = 28

export interface TreeSelection {
  fileIds: string[]
  folderIds: string[]
  /** Primary display name for dialog titles. */
  label: string
}

interface DragPayload {
  fileIds: string[]
  folderIds: string[]
  label: string
  /** Dragged folders + their descendants — never valid drop targets. */
  invalidFolderTargets: Set<string>
}

interface FileTreeProps {
  canEdit: boolean
  activeFileId: string | null
  uploads: FileUploadItem[]
  onOpenFile: (file: FileRecord) => void
  onStartUpload: (files: File[], folderId: string | null) => void
  onDownloadFile: (file: FileRecord) => void
  onMoveRequest: (selection: TreeSelection) => void
  onArchiveRequest: (selection: TreeSelection) => void
  onNewFileRequest: (folderId: string | null) => void
  onNewFolderRequest: (parentId: string | null) => void
  /** The unnamed node being created in place, if any — owned by the provider
   * because the panel "+" and the content-screen empty state also open one. */
  draft: TreeDraft | null
  onDraftCommit: (name: string) => void
  onDraftCancel: () => void
  /** Upload/new-file default target: last-focused folder (file click → its parent). */
  onFocusedFolderChange: (folderId: string | null) => void
  onRetryUpload: (localId: string) => void
  onCancelUpload: (localId: string) => void
  /** A rename must reach the open tab (label + kind) and the content cache. */
  onFileRenamed: (record: FileRecord) => void
}

const rowKey = (row: TreeRow): string => {
  switch (row.type) {
    case 'folder':
      return `folder:${row.folder.id}`
    case 'file':
      return `file:${row.file.id}`
    case 'upload':
      return `upload:${row.item.localId}`
    // Stable across the create round trip: a rejected name re-enables the same
    // input rather than remounting an empty one.
    case 'draft':
      return `draft:${row.kind}:${folderKey(row.parentId)}`
  }
}

/**
 * The panel-row grammar at tree density: tier-1 text at rest so only the
 * background moves, on the ratified fill ladder (hover fill-2 → selected
 * fill-1). Height stays 28px — this is an explorer, not a nav list.
 */
function treeRowClass(selected: boolean, extra?: string) {
  return cn(
    'group flex h-7 cursor-pointer select-none items-center gap-1.5 rounded-sm pr-1 text-xs text-(--text-primary) transition-colors',
    selected ? 'bg-fill-1 hover:bg-fill-1' : 'hover:bg-fill-2',
    extra
  )
}

/**
 * The one editable node in the tree — renaming an existing row or naming a
 * draft one. Both share the contract: Enter commits, Escape cancels, blur
 * commits, an empty or unchanged name cancels.
 */
function InlineNameInput({
  initial,
  seedValue,
  label,
  placeholder,
  pending = false,
  onCommit,
  onCancel,
}: {
  initial: string
  /** Pre-filled text that still counts as a change (a re-armed draft's typed
   * name: Enter must RETRY it, whereas an unchanged rename must cancel). */
  seedValue?: string
  label: string
  placeholder?: string
  /** Create in flight: the field stays mounted and readOnly so a rejected name
   * survives the round trip instead of being retyped. */
  pending?: boolean
  onCommit: (name: string) => void
  onCancel: () => void
}) {
  const [value, setValue] = React.useState(seedValue ?? initial)
  const inputRef = React.useRef<HTMLInputElement>(null)
  // Blur commits — but Radix hands focus back to the menu's trigger AFTER this
  // field mounts, and that stolen focus is not the user leaving the field. Until
  // the field has settled, a blur re-claims focus instead of committing;
  // otherwise the edit cancels itself ~150ms after opening.
  const settledRef = React.useRef(false)

  React.useEffect(() => {
    const frame = requestAnimationFrame(() => {
      inputRef.current?.focus()
      inputRef.current?.select()
    })
    const settle = setTimeout(() => {
      settledRef.current = true
    }, 300)
    return () => {
      cancelAnimationFrame(frame)
      clearTimeout(settle)
    }
  }, [])

  const wasPending = React.useRef(pending)
  React.useEffect(() => {
    if (wasPending.current && !pending) {
      inputRef.current?.focus()
      inputRef.current?.select()
    }
    wasPending.current = pending
  }, [pending])

  const error = value.trim() ? fileNameError(value) : null

  const resolve = (fromBlur: boolean) => {
    if (pending) return
    const trimmed = value.trim()
    if (!trimmed || trimmed === initial) {
      onCancel()
      return
    }
    if (fileNameError(trimmed)) {
      // Enter keeps the field open so the red border can be acted on; leaving
      // the field is the user giving up, so it discards rather than trapping.
      if (fromBlur) onCancel()
      return
    }
    onCommit(trimmed)
  }

  return (
    <>
      <input
        ref={inputRef}
        value={value}
        readOnly={pending}
        placeholder={placeholder}
        autoComplete="off"
        spellCheck={false}
        aria-label={label}
        aria-invalid={error ? true : undefined}
        onChange={e => setValue(e.target.value)}
        onClick={e => e.stopPropagation()}
        onKeyDown={e => {
          e.stopPropagation()
          if (e.key === 'Enter') {
            e.preventDefault()
            resolve(false)
          } else if (e.key === 'Escape') {
            e.preventDefault()
            onCancel()
          }
        }}
        onBlur={event => {
          if (!settledRef.current) {
            event.currentTarget.focus()
            return
          }
          resolve(true)
        }}
        className={cn(
          'min-w-0 flex-1 rounded-sm border bg-background px-1 py-0 font-mono text-xs text-foreground focus:outline-none',
          error ? 'border-destructive' : 'border-primary/40'
        )}
      />
      {error && <span className="shrink-0 text-xs text-(--status-danger-1)">{error}</span>}
      {pending && (
        <Loader2
          size={12}
          strokeWidth={1.5}
          className="shrink-0 motion-safe:animate-spin text-muted-foreground"
          aria-hidden="true"
        />
      )}
    </>
  )
}

/**
 * The workspace file tree: folders + files off the org-wide index (expand/
 * collapse is pure UI state — no per-folder fetches), virtualized rows,
 * drag-to-move (internal) and drag-to-upload (OS files), inline rename,
 * context + kebab menus.
 */
export function FileTree({
  canEdit,
  activeFileId,
  uploads,
  onOpenFile,
  onStartUpload,
  onDownloadFile,
  onMoveRequest,
  onArchiveRequest,
  onNewFileRequest,
  onNewFolderRequest,
  draft,
  onDraftCommit,
  onDraftCancel,
  onFocusedFolderChange,
  onRetryUpload,
  onCancelUpload,
  onFileRenamed,
}: FileTreeProps) {
  const foldersQuery = useFileFolders('active')
  const folders = React.useMemo(() => foldersQuery.data ?? [], [foldersQuery.data])
  const filesIndex = useFilesIndex()

  const [expanded, setExpanded] = React.useState<Set<string>>(new Set())
  const [selectedFiles, setSelectedFiles] = React.useState<Set<string>>(new Set())
  const [selectedFolders, setSelectedFolders] = React.useState<Set<string>>(new Set())
  const [renaming, setRenaming] = React.useState<{ kind: 'file' | 'folder'; id: string } | null>(null)
  const [pendingRenames, setPendingRenames] = React.useState<Map<string, string>>(new Map())
  const [dropTarget, setDropTarget] = React.useState<string | null>(null)

  const dragPayloadRef = React.useRef<DragPayload | null>(null)
  const scrollRef = React.useRef<HTMLDivElement>(null)

  const renameFile = useRenameFile()
  const renameFolder = useRenameFolder()
  const moveFiles = useMoveFiles()
  const reparentFolder = useReparentFolder()

  const onMutationError = React.useCallback(
    (fallback: string) => (e: unknown) => {
      if (isWorkspaceLimitError(e)) {
        handleWorkspaceLimit(e)
      } else {
        toast.error(getErrorMessage(e, fallback))
      }
    },
    []
  )

  const rows = React.useMemo(
    () => buildTreeRows(folders, expanded, filesIndex.byFolder, uploads, draft),
    [folders, expanded, filesIndex.byFolder, uploads, draft]
  )

  const virtualizer = useVirtualizer({
    count: rows.length,
    getScrollElement: () => scrollRef.current,
    estimateSize: () => ROW_HEIGHT,
    overscan: 12,
  })

  // ── Draft (inline create) ──────────────────────────────────────────────────
  // A draft inside a collapsed folder has nowhere to render — buildTreeRows
  // only descends into expanded ones.
  const draftParentId = draft?.parentId ?? null
  React.useEffect(() => {
    if (!draftParentId) return
    setExpanded(prev => (prev.has(draftParentId) ? prev : new Set(prev).add(draftParentId)))
  }, [draftParentId])

  // Only one editable node at a time — opening a draft retires an in-progress
  // rename (startRename does the reverse).
  React.useEffect(() => {
    if (draft) setRenaming(null)
  }, [draft])

  const draftIndex = draft ? rows.findIndex(row => row.type === 'draft') : -1
  React.useEffect(() => {
    if (draftIndex >= 0) virtualizer.scrollToIndex(draftIndex)
  }, [draftIndex, virtualizer])

  const startRename = (kind: 'file' | 'folder', id: string) => {
    onDraftCancel()
    setRenaming({ kind, id })
  }

  // ── Selection ──────────────────────────────────────────────────────────────
  const clearSelection = () => {
    setSelectedFiles(new Set())
    setSelectedFolders(new Set())
  }

  const selectionFor = (row: { type: 'file'; file: FileRecord } | { type: 'folder'; folder: FolderRecord }): TreeSelection => {
    const inSelection =
      row.type === 'file' ? selectedFiles.has(row.file.id) : selectedFolders.has(row.folder.id)
    if (inSelection && selectedFiles.size + selectedFolders.size > 1) {
      return {
        fileIds: [...selectedFiles],
        folderIds: [...selectedFolders],
        label: row.type === 'file' ? row.file.original_name : row.folder.name,
      }
    }
    return row.type === 'file'
      ? { fileIds: [row.file.id], folderIds: [], label: row.file.original_name }
      : { fileIds: [], folderIds: [row.folder.id], label: row.folder.name }
  }

  const handleFileClick = (file: FileRecord, e: React.MouseEvent) => {
    if (e.metaKey || e.ctrlKey) {
      setSelectedFiles(prev => {
        const next = new Set(prev)
        if (next.has(file.id)) next.delete(file.id)
        else next.add(file.id)
        return next
      })
      return
    }
    setSelectedFiles(new Set([file.id]))
    setSelectedFolders(new Set())
    onFocusedFolderChange(file.folder_id)
    track('file_opened', { file_type: fileExtension(file.original_name) })
    onOpenFile(file)
  }

  const toggleExpanded = (folderId: string) => {
    setExpanded(prev => {
      const next = new Set(prev)
      if (next.has(folderId)) next.delete(folderId)
      else next.add(folderId)
      return next
    })
  }

  const handleFolderClick = (folder: FolderRecord, e: React.MouseEvent) => {
    // A provisional row has no server id yet — focusing it would aim uploads
    // and new-file drafts at a placeholder the backend has never heard of.
    if (isPendingId(folder.id)) return
    if (e.metaKey || e.ctrlKey) {
      setSelectedFolders(prev => {
        const next = new Set(prev)
        if (next.has(folder.id)) next.delete(folder.id)
        else next.add(folder.id)
        return next
      })
      return
    }
    setSelectedFolders(new Set([folder.id]))
    setSelectedFiles(new Set())
    onFocusedFolderChange(folder.id)
    toggleExpanded(folder.id)
  }

  // ── Rename ─────────────────────────────────────────────────────────────────
  const commitRename = (kind: 'file' | 'folder', id: string, name: string) => {
    setRenaming(null)
    setPendingRenames(prev => new Map(prev).set(id, name))
    const done = () =>
      setPendingRenames(prev => {
        const next = new Map(prev)
        next.delete(id)
        return next
      })
    if (kind === 'file') {
      renameFile.mutate(
        { id, name },
        {
          onSuccess: record => {
            track('file_renamed')
            onFileRenamed(record)
            done()
          },
          onError: e => {
            done()
            onMutationError('Failed to rename file')(e)
          },
        }
      )
    } else {
      renameFolder.mutate(
        { id, name },
        {
          onSuccess: done,
          onError: e => {
            done()
            onMutationError('Failed to rename folder')(e)
          },
        }
      )
    }
  }

  // ── Drag & drop ────────────────────────────────────────────────────────────
  const beginDrag = (
    row: { type: 'file'; file: FileRecord } | { type: 'folder'; folder: FolderRecord },
    e: React.DragEvent
  ) => {
    const selection = selectionFor(row)
    setSelectedFiles(new Set(selection.fileIds))
    setSelectedFolders(new Set(selection.folderIds))

    const invalidFolderTargets = new Set<string>()
    for (const folderId of selection.folderIds) {
      for (const id of collectSubtreeIds(folders, folderId)) invalidFolderTargets.add(id)
    }
    dragPayloadRef.current = {
      fileIds: selection.fileIds,
      folderIds: selection.folderIds,
      label: selection.label,
      invalidFolderTargets,
    }
    e.dataTransfer.setData(INTERNAL_MIME, JSON.stringify({ fileIds: selection.fileIds, folderIds: selection.folderIds }))
    e.dataTransfer.effectAllowed = 'move'

    const extra = selection.fileIds.length + selection.folderIds.length - 1
    const ghost = document.createElement('div')
    ghost.textContent = extra > 0 ? `${selection.label} +${extra}` : selection.label
    ghost.className =
      'pointer-events-none fixed left-0 top-0 z-50 rounded-md border border-fill-2 bg-popover px-2 py-1 font-mono text-xs text-popover-foreground shadow-md'
    document.body.appendChild(ghost)
    e.dataTransfer.setDragImage(ghost, 10, 10)
    requestAnimationFrame(() => ghost.remove())
  }

  const moveSelectionTo = async (payload: DragPayload, targetFolderId: string | null) => {
    const movedLabel =
      payload.fileIds.length + payload.folderIds.length === 1
        ? payload.label
        : `${payload.fileIds.length + payload.folderIds.length} items`
    try {
      if (payload.fileIds.length > 0) {
        await moveFiles.mutateAsync({ file_ids: payload.fileIds, target_folder_id: targetFolderId })
        track('files_moved', { count: payload.fileIds.length })
      }
      for (const folderId of payload.folderIds) {
        const folder = folders.find(f => f.id === folderId)
        if (folder && folder.parent_id === targetFolderId) continue
        // parent_id alone is ignored — reparent:true rides along (null = root).
        await reparentFolder.mutateAsync({ id: folderId, parentId: targetFolderId })
      }
      toast.success(`Moved ${movedLabel}`)
      clearSelection()
    } catch (e) {
      // A 409 (folder into itself/descendant) surfaces its detail here.
      onMutationError('Failed to move')(e)
    }
  }

  const dragOverHandler = (targetFolderId: string | null) => (e: React.DragEvent) => {
    const isFiles = e.dataTransfer.types.includes('Files')
    const isInternal = e.dataTransfer.types.includes(INTERNAL_MIME)
    if (!isFiles && !isInternal) return
    if (isFiles && !canEdit) return
    if (targetFolderId !== null && isPendingId(targetFolderId)) {
      // Refuse without bubbling (a bare return would let the root zone offer
      // "move to root") — but still CANCEL the event: an un-cancelled dragover
      // over an OS-file drag re-enables the browser default, and the drop
      // would navigate away to open the file. dropEffect 'none' keeps the
      // no-drop cursor; the drop itself dies in dropHandler's pending guard.
      e.preventDefault()
      e.stopPropagation()
      e.dataTransfer.dropEffect = 'none'
      setDropTarget(null)
      return
    }
    if (isInternal) {
      const payload = dragPayloadRef.current
      if (!payload) return
      if (targetFolderId !== null && payload.invalidFolderTargets.has(targetFolderId)) {
        // Swallow it: without this the event bubbles to the root drop zone,
        // which WOULD accept — so hovering a folder over itself or a
        // descendant would silently offer "move to root" instead of refusing.
        e.stopPropagation()
        setDropTarget(null)
        return
      }
    }
    e.preventDefault()
    e.stopPropagation()
    e.dataTransfer.dropEffect = isInternal ? 'move' : 'copy'
    setDropTarget(folderKey(targetFolderId))
  }

  const dropHandler = (targetFolderId: string | null) => (e: React.DragEvent) => {
    e.preventDefault()
    e.stopPropagation()
    setDropTarget(null)
    // Refuse, and refuse HERE: bubbling to the container would land the drop
    // at root — a persisted move the user never aimed for.
    if (targetFolderId !== null && isPendingId(targetFolderId)) return
    if (e.dataTransfer.files.length > 0) {
      if (canEdit) onStartUpload(Array.from(e.dataTransfer.files), targetFolderId)
      return
    }
    const payload = dragPayloadRef.current
    dragPayloadRef.current = null
    if (!payload || !canEdit) return
    if (targetFolderId !== null && payload.invalidFolderTargets.has(targetFolderId)) return
    void moveSelectionTo(payload, targetFolderId)
  }

  // ── Row renderers ──────────────────────────────────────────────────────────
  const renderFolderRow = (row: Extract<TreeRow, { type: 'folder' }>) => {
    const { folder, depth, expanded: isExpanded } = row
    // Optimistically-created, still awaiting its server id: rendered like any
    // folder, but every action that would send the placeholder id is withheld
    // (menus, drag, drop, focus). The window closes when the record lands.
    const isProvisional = isPendingId(folder.id)
    const selected = selectedFolders.has(folder.id)
    const isDropTarget = dropTarget === folder.id
    const isRenaming = renaming?.kind === 'folder' && renaming.id === folder.id
    const displayName = pendingRenames.get(folder.id) ?? folder.name

    const rowContent = (
      <div
        role="treeitem"
        aria-expanded={isExpanded}
        aria-selected={selected}
        tabIndex={0}
        draggable={canEdit && !isRenaming && !isProvisional}
        onClick={e => handleFolderClick(folder, e)}
        onKeyDown={e => {
          if (e.target !== e.currentTarget) return
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault()
            handleFolderClick(folder, e as unknown as React.MouseEvent)
          }
        }}
        onDragStart={e => beginDrag({ type: 'folder', folder }, e)}
        onDragEnd={() => {
          dragPayloadRef.current = null
          setDropTarget(null)
        }}
        onDragOver={dragOverHandler(folder.id)}
        onDrop={dropHandler(folder.id)}
        title={folder.path}
        className={treeRowClass(
          selected,
          isDropTarget ? 'bg-primary/10 text-foreground outline-1 outline-primary/50' : undefined
        )}
        style={{ paddingLeft: `${6 + depth * 14}px` }}
      >
        <ChevronRight
          size={12}
          strokeWidth={1.5}
          className={cn('shrink-0 text-muted-foreground transition-transform', isExpanded && 'rotate-90')}
          aria-hidden="true"
        />
        <Folder size={14} strokeWidth={1.5} className="shrink-0 text-muted-foreground" aria-hidden="true" />
        {isRenaming ? (
          <InlineNameInput
            initial={folder.name}
            label={`Rename ${folder.name}`}
            onCommit={name => commitRename('folder', folder.id, name)}
            onCancel={() => setRenaming(null)}
          />
        ) : (
          <span className="min-w-0 flex-1 truncate">{displayName}</span>
        )}
        {canEdit && !isRenaming && !isProvisional && (
          <DropdownMenu>
            <DropdownMenuTrigger asChild onClick={e => e.stopPropagation()}>
              <button
                type="button"
                aria-label={`Folder actions for ${folder.name}`}
                className="flex h-5 w-5 shrink-0 items-center justify-center rounded-sm opacity-0 transition-opacity hover:bg-fill-1 focus:outline-none focus-visible:opacity-100 focus-visible:shadow-focus group-hover:opacity-100 data-[state=open]:opacity-100"
              >
                <MoreHorizontal size={12} strokeWidth={1.5} aria-hidden="true" />
              </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start" onClick={e => e.stopPropagation()} onCloseAutoFocus={event => event.preventDefault()}>
              <DropdownMenuItem onClick={() => onNewFileRequest(folder.id)}>
                <FilePlus size={14} strokeWidth={1.5} aria-hidden="true" />
                New file
              </DropdownMenuItem>
              <DropdownMenuItem onClick={() => onNewFolderRequest(folder.id)}>
                <FolderPlus size={14} strokeWidth={1.5} aria-hidden="true" />
                New folder
              </DropdownMenuItem>
              <DropdownMenuItem onClick={() => startRename('folder', folder.id)}>
                <Pencil size={14} strokeWidth={1.5} aria-hidden="true" />
                Rename
              </DropdownMenuItem>
              <DropdownMenuItem onClick={() => onMoveRequest(selectionFor({ type: 'folder', folder }))}>
                <FolderInput size={14} strokeWidth={1.5} aria-hidden="true" />
                Move to…
              </DropdownMenuItem>
              <DropdownMenuItem
                variant="destructive"
                onClick={() => onArchiveRequest(selectionFor({ type: 'folder', folder }))}
              >
                <Trash2 size={14} strokeWidth={1.5} aria-hidden="true" />
                Archive
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        )}
      </div>
    )

    if (!canEdit || isProvisional) return rowContent
    return (
      <ContextMenu>
        <ContextMenuTrigger asChild>{rowContent}</ContextMenuTrigger>
        <ContextMenuContent onCloseAutoFocus={event => event.preventDefault()}>
          <ContextMenuItem onSelect={() => onNewFileRequest(folder.id)}>
            <FilePlus size={14} strokeWidth={1.5} aria-hidden="true" />
            New file
          </ContextMenuItem>
          <ContextMenuItem onSelect={() => onNewFolderRequest(folder.id)}>
            <FolderPlus size={14} strokeWidth={1.5} aria-hidden="true" />
            New folder
          </ContextMenuItem>
          <ContextMenuSeparator />
          <ContextMenuItem onSelect={() => startRename('folder', folder.id)}>
            <Pencil size={14} strokeWidth={1.5} aria-hidden="true" />
            Rename
          </ContextMenuItem>
          <ContextMenuItem onSelect={() => onMoveRequest(selectionFor({ type: 'folder', folder }))}>
            <FolderInput size={14} strokeWidth={1.5} aria-hidden="true" />
            Move to…
          </ContextMenuItem>
          <ContextMenuItem
            variant="destructive"
            onSelect={() => onArchiveRequest(selectionFor({ type: 'folder', folder }))}
          >
            <Trash2 size={14} strokeWidth={1.5} aria-hidden="true" />
            Archive
          </ContextMenuItem>
        </ContextMenuContent>
      </ContextMenu>
    )
  }

  const renderFileRow = (row: Extract<TreeRow, { type: 'file' }>) => {
    const { file, depth } = row
    const selected = selectedFiles.has(file.id) || file.id === activeFileId
    const isRenaming = renaming?.kind === 'file' && renaming.id === file.id
    const displayName = pendingRenames.get(file.id) ?? file.original_name
    const Icon = fileTypeIcon(fileExtension(file.original_name) ?? '')

    const rowContent = (
      <div
        role="treeitem"
        aria-selected={selected}
        tabIndex={0}
        draggable={canEdit && !isRenaming}
        onClick={e => handleFileClick(file, e)}
        onKeyDown={e => {
          if (e.target !== e.currentTarget) return
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault()
            handleFileClick(file, e as unknown as React.MouseEvent)
          }
        }}
        onDragStart={e => beginDrag({ type: 'file', file }, e)}
        onDragEnd={() => {
          dragPayloadRef.current = null
          setDropTarget(null)
        }}
        onDragOver={dragOverHandler(file.folder_id)}
        onDrop={dropHandler(file.folder_id)}
        title={file.original_name}
        className={treeRowClass(selected)}
        style={{ paddingLeft: `${6 + depth * 14 + 16}px` }}
      >
        <Icon size={14} strokeWidth={1.5} className="shrink-0 text-muted-foreground" aria-hidden="true" />
        {isRenaming ? (
          <InlineNameInput
            initial={file.original_name}
            label={`Rename ${file.original_name}`}
            onCommit={name => commitRename('file', file.id, name)}
            onCancel={() => setRenaming(null)}
          />
        ) : (
          <span className="min-w-0 flex-1 truncate font-mono">{displayName}</span>
        )}
        <DropdownMenu>
          <DropdownMenuTrigger asChild onClick={e => e.stopPropagation()}>
            <button
              type="button"
              aria-label={`File actions for ${file.original_name}`}
              className="flex h-5 w-5 shrink-0 items-center justify-center rounded-sm opacity-0 transition-opacity hover:bg-fill-1 focus:outline-none focus-visible:opacity-100 focus-visible:shadow-focus group-hover:opacity-100 data-[state=open]:opacity-100"
            >
              <MoreHorizontal size={12} strokeWidth={1.5} aria-hidden="true" />
            </button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start" onClick={e => e.stopPropagation()} onCloseAutoFocus={event => event.preventDefault()}>
            <DropdownMenuItem onClick={() => onOpenFile(file)}>Open</DropdownMenuItem>
            <DropdownMenuItem onClick={() => onDownloadFile(file)}>
              <Download size={14} strokeWidth={1.5} aria-hidden="true" />
              Download
            </DropdownMenuItem>
            {canEdit && (
              <>
                <DropdownMenuItem onClick={() => startRename('file', file.id)}>
                  <Pencil size={14} strokeWidth={1.5} aria-hidden="true" />
                  Rename
                </DropdownMenuItem>
                <DropdownMenuItem onClick={() => onMoveRequest(selectionFor({ type: 'file', file }))}>
                  <FolderInput size={14} strokeWidth={1.5} aria-hidden="true" />
                  Move to…
                </DropdownMenuItem>
                <DropdownMenuItem
                  variant="destructive"
                  onClick={() => onArchiveRequest(selectionFor({ type: 'file', file }))}
                >
                  <Trash2 size={14} strokeWidth={1.5} aria-hidden="true" />
                  Archive
                </DropdownMenuItem>
              </>
            )}
          </DropdownMenuContent>
        </DropdownMenu>
      </div>
    )

    return (
      <ContextMenu>
        <ContextMenuTrigger asChild>{rowContent}</ContextMenuTrigger>
        <ContextMenuContent onCloseAutoFocus={event => event.preventDefault()}>
          <ContextMenuItem onSelect={() => onOpenFile(file)}>Open</ContextMenuItem>
          <ContextMenuItem onSelect={() => onDownloadFile(file)}>
            <Download size={14} strokeWidth={1.5} aria-hidden="true" />
            Download
          </ContextMenuItem>
          {canEdit && (
            <>
              <ContextMenuSeparator />
              <ContextMenuItem onSelect={() => startRename('file', file.id)}>
                <Pencil size={14} strokeWidth={1.5} aria-hidden="true" />
                Rename
              </ContextMenuItem>
              <ContextMenuItem onSelect={() => onMoveRequest(selectionFor({ type: 'file', file }))}>
                <FolderInput size={14} strokeWidth={1.5} aria-hidden="true" />
                Move to…
              </ContextMenuItem>
              <ContextMenuItem
                variant="destructive"
                onSelect={() => onArchiveRequest(selectionFor({ type: 'file', file }))}
              >
                <Trash2 size={14} strokeWidth={1.5} aria-hidden="true" />
                Archive
              </ContextMenuItem>
            </>
          )}
        </ContextMenuContent>
      </ContextMenu>
    )
  }

  const renderDraftRow = (row: Extract<TreeRow, { type: 'draft' }>) => {
    const isFolder = row.kind === 'folder'
    const DraftIcon = isFolder ? Folder : fileTypeIcon('')
    return (
      <div
        className="flex h-7 items-center gap-1.5 rounded-sm pr-1 text-xs text-(--text-primary)"
        style={{ paddingLeft: `${6 + row.depth * 14 + (isFolder ? 0 : 16)}px` }}
      >
        {/* The chevron gutter a real folder row occupies — a draft has nothing
            to expand, but the name must still line up with its siblings. */}
        {isFolder && <span className="w-3 shrink-0" aria-hidden="true" />}
        <DraftIcon size={14} strokeWidth={1.5} className="shrink-0 text-muted-foreground" aria-hidden="true" />
        <InlineNameInput
          initial=""
          seedValue={draft?.initialName}
          label={isFolder ? 'New folder name' : 'New file name'}
          placeholder={isFolder ? 'folder' : 'notes.md'}
          onCommit={onDraftCommit}
          onCancel={onDraftCancel}
        />
      </div>
    )
  }

  const renderRow = (row: TreeRow) => {
    switch (row.type) {
      case 'folder':
        return renderFolderRow(row)
      case 'file':
        return renderFileRow(row)
      case 'draft':
        return renderDraftRow(row)
      case 'upload':
        return (
          <div
            className="flex h-7 items-center gap-1.5 rounded-sm pr-1 text-xs text-(--text-secondary)"
            style={{ paddingLeft: `${6 + row.depth * 14 + 16}px` }}
          >
            {row.item.status === 'failed' ? (
              <>
                <span className="min-w-0 flex-1 truncate font-mono text-destructive" title={row.item.error}>
                  {row.item.file.name}
                </span>
                <button
                  type="button"
                  onClick={() => onRetryUpload(row.item.localId)}
                  className="shrink-0 rounded-sm px-1 text-xs hover:bg-fill-1"
                >
                  Retry
                </button>
                <button
                  type="button"
                  aria-label="Dismiss failed upload"
                  onClick={() => onCancelUpload(row.item.localId)}
                  className="flex h-5 w-5 shrink-0 items-center justify-center rounded-sm hover:bg-fill-1"
                >
                  <X size={12} strokeWidth={1.5} aria-hidden="true" />
                </button>
              </>
            ) : (
              <>
                <Loader2 size={12} strokeWidth={1.5} className="shrink-0 motion-safe:animate-spin" aria-hidden="true" />
                <span className="min-w-0 flex-1 truncate font-mono">{row.item.file.name}</span>
                <span className="shrink-0 font-mono text-2xs tabular-nums">
                  {row.item.progress >= 1 ? '…' : `${Math.round(row.item.progress * 100)}%`}
                </span>
                <button
                  type="button"
                  aria-label={`Cancel upload of ${row.item.file.name}`}
                  onClick={() => onCancelUpload(row.item.localId)}
                  className="flex h-5 w-5 shrink-0 items-center justify-center rounded-sm hover:bg-fill-1"
                >
                  <X size={12} strokeWidth={1.5} aria-hidden="true" />
                </button>
              </>
            )}
          </div>
        )
    }
  }

  // A failed load must never read as "you have no files" — that invites a user
  // to conclude their data is gone.
  const isTreeLoading = foldersQuery.isLoading || filesIndex.isLoading
  const hasError = foldersQuery.isError || filesIndex.isError
  const isEmpty = !isTreeLoading && !hasError && rows.length === 0
  const retryAll = () => {
    if (foldersQuery.isError) void foldersQuery.refetch()
    if (filesIndex.isError) void filesIndex.refetch()
  }

  return (
    <div
      ref={scrollRef}
      role="tree"
      aria-label="Files"
      className={cn(
        'min-h-0 grow overflow-y-auto no-scrollbar',
        isEmpty ? 'p-0' : 'p-2',
        dropTarget === 'root' && 'rounded-sm bg-primary/5 outline-1 outline-dashed outline-primary/40'
      )}
      onDragOver={dragOverHandler(null)}
      onDrop={dropHandler(null)}
      onDragLeave={e => {
        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setDropTarget(null)
      }}
      onClick={e => {
        if (e.target === e.currentTarget) {
          clearSelection()
          onFocusedFolderChange(null)
        }
      }}
    >
      {isTreeLoading && rows.length === 0 ? (
        <div className="px-2 py-1.5 text-xs text-(--text-tier-3)">Loading…</div>
      ) : hasError && rows.length === 0 ? (
        <div className="px-2 py-1.5">
          <p className="text-xs text-muted-foreground">Couldn&apos;t load files.</p>
          <button
            type="button"
            onClick={retryAll}
            className="mt-1 rounded-sm text-xs text-primary hover:underline focus:outline-none focus-visible:shadow-focus"
          >
            Try again
          </button>
        </div>
      ) : isEmpty ? (
        <div className="flex h-full items-center p-2">
          <div className="flex w-full flex-col items-center gap-y-3 p-3 text-center">
            <span className="text-base font-semibold text-(--text-tier-3)">
              No files yet
            </span>
            <span className="text-sm text-(--text-tier-3)">
              {canEdit
                ? 'Drop files here, or use + to upload or create one.'
                : 'Your files will be listed here when added.'}
            </span>
          </div>
        </div>
      ) : (
        <>
          <div className="relative w-full" style={{ height: virtualizer.getTotalSize() }}>
            {virtualizer.getVirtualItems().map(virtualRow => (
              // Keyed by row IDENTITY, not index: an upload retiring above an
              // in-progress inline rename must not remount (and reset) its input.
              <div
                key={rowKey(rows[virtualRow.index])}
                className="absolute left-0 top-0 w-full"
                style={{ height: virtualRow.size, transform: `translateY(${virtualRow.start}px)` }}
              >
                {renderRow(rows[virtualRow.index])}
              </div>
            ))}
          </div>
          {/* Folders resolve in one request; the file index can still be
              paging in behind them on a cold multi-page load. Without this
              the tree reads as "folders but no files" with zero feedback. */}
          {filesIndex.isLoading && (
            <div className="flex h-7 items-center gap-1.5 px-2 text-xs text-(--text-tier-3)">
              <Loader2 size={12} strokeWidth={1.5} className="motion-safe:animate-spin" aria-hidden="true" />
              Loading files…
            </div>
          )}
        </>
      )}
    </div>
  )
}
