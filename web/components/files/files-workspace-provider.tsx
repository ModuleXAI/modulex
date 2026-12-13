// Modified for the self-hosted version of ModuleX.
"use client"

import * as React from 'react'
import { useSettingsDialogStore } from '@/stores/settings-dialog-store'
import { useQueryClient } from '@tanstack/react-query'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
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
import { ArchivedDialog } from '@/components/files/archived-dialog'
import { MoveDialog } from '@/components/files/file-dialogs'
import type { TreeSelection } from '@/components/files/file-tree'
import { collectSubtreeIds, type TreeDraft } from '@/components/files/folder-tree'
import {
  isPendingId,
  useBulkArchiveFiles,
  useCreateFolder,
  useFileFolders,
  useMoveFiles,
  useReparentFolder,
} from '@/hooks/use-files'
import { nanoid } from 'nanoid'
import { useFileUploads, type FileUploadItem } from '@/hooks/use-file-uploads'
import { useOpenTabs, type OpenTab } from '@/hooks/use-open-tabs'
import { useFileSaver, type FileSaver } from '@/hooks/use-file-editor'
import { fileContentKeys, type FileContent } from '@/hooks/use-file-content'
import { isDraftDirty, useFileEditorStore } from '@/stores/file-editor-store'
import { useOrganizationRole } from '@/hooks/use-organization-role'
import { useAppOrganization } from '@/hooks/use-app-organization'
import { useMinSm } from '@/hooks/use-min-sm'
import { useShellStore } from '@/stores/shell-store'
import { filesAPI } from '@/lib/api/files'
import { fileExtension } from '@/lib/files/file-kinds'
import type { FileView, FileViewChoices } from '@/lib/files/view-mode'
import { getAttachmentTypeByName } from '@/lib/attachments/attachment-types'
import { isWorkspaceLimitError } from '@/lib/api/limit-error'
import { handleWorkspaceLimit } from '@/lib/limits/notice'
import { track } from '@/lib/analytics'
import { getErrorMessage } from '@/lib/utils/get-error-message'
import type { FileRecord, FolderRecord } from '@/types/files'

interface FilesWorkspaceValue {
  canEdit: boolean
  archivedOpen: boolean
  setArchivedOpen: (open: boolean) => void

  /** Explicit Source/Preview picks, keyed by file id. See lib/files/view-mode. */
  viewChoices: FileViewChoices
  setViewChoice: (fileId: string, view: FileView) => void

  tabs: OpenTab[]
  activeId: string | null
  activeTab: OpenTab | null
  dirtyIds: ReadonlySet<string>
  openFile: (file: FileRecord) => void
  activateTab: (fileId: string) => void
  requestCloseTab: (fileId: string) => void
  updateTabName: (fileId: string, name: string) => void
  saver: FileSaver
  autoFocusFileId: string | null

  folders: FolderRecord[]
  focusedFolder: FolderRecord | null
  setFocusedFolderId: (folderId: string | null) => void

  uploads: FileUploadItem[]
  uploadsUnavailable: boolean
  startUpload: (
    files: File[],
    folderId?: string | null,
    options?: { onRegistered?: (record: FileRecord) => void }
  ) => void
  retryUpload: (localId: string) => void
  dismissUpload: (localId: string) => void

  downloadFile: (fileId: string, fallbackName: string) => void
  handleFileRenamed: (record: FileRecord) => void
  /** Shared mutation-error sink: limit denials route to the upgrade CTA. */
  onMutationError: (fallback: string) => (e: unknown) => void
  requestMove: (selection: TreeSelection) => void
  requestArchive: (selection: TreeSelection) => void
  requestNewFile: (folderId: string | null) => void
  requestNewFolder: (parentId: string | null) => void
  /** Inline create: an unnamed row in the tree, named in place. */
  draft: TreeDraft | null
  commitDraft: (name: string) => void
  cancelDraft: () => void
}

const FilesWorkspaceContext = React.createContext<FilesWorkspaceValue | null>(null)

export function useFilesWorkspace(): FilesWorkspaceValue {
  const value = React.useContext(FilesWorkspaceContext)
  if (!value) {
    throw new Error('useFilesWorkspace must be used inside <FilesWorkspaceProvider>')
  }
  return value
}

/**
 * Shared state for the Files workspace, mounted ABOVE both the shell panel
 * (file tree) and the content screen (tabs + editor) — SectionShell renders
 * those as siblings, so anything they share has to live here.
 *
 * It also decides the lifetime of the save engine and the upload queue: the
 * panel unmounts whenever ⌘B collapses it, which would strand an in-flight
 * transfer if the queue lived down there. Mounted here, both survive the
 * collapse and flush when the whole section unmounts.
 */
export function FilesWorkspaceProvider({ children }: { children: React.ReactNode }) {
  const openSettings = useSettingsDialogStore(state => state.openSettings)
  const queryClient = useQueryClient()
  const { canEdit } = useOrganizationRole()
  const { organizationId } = useAppOrganization()
  const isMinSm = useMinSm()

  const [archivedOpen, setArchivedOpen] = React.useState(false)
  const [viewChoices, setViewChoices] = React.useState<Record<string, FileView>>({})
  const [focusedFolderId, setFocusedFolderId] = React.useState<string | null>(null)

  const setViewChoice = React.useCallback((fileId: string, view: FileView) => {
    setViewChoices(prev => ({ ...prev, [fileId]: view }))
  }, [])
  // A choice belongs to an open tab. Closing the tab retires it, so reopening
  // the file lands on the automatic default rather than a stale pick.
  const dropViewChoices = React.useCallback((fileIds: readonly string[]) => {
    setViewChoices(prev => {
      if (!fileIds.some(id => id in prev)) return prev
      const next = { ...prev }
      for (const id of fileIds) delete next[id]
      return next
    })
  }, [])

  const tabs = useOpenTabs()
  const closeDraft = useFileEditorStore(state => state.closeDraft)
  // Membership-keyed selector: re-renders only when the dirty SET changes, not
  // on every keystroke.
  const dirtyKey = useFileEditorStore(state =>
    Object.values(state.drafts)
      .filter(isDraftDirty)
      .map(draft => draft.fileId)
      .sort()
      .join(',')
  )
  const dirtyIds = React.useMemo(
    () => new Set(dirtyKey ? dirtyKey.split(',') : []),
    [dirtyKey]
  )

  const saver = useFileSaver({
    onSaved: tabs.updateTabMeta,
    getFileName: fileId => tabs.tabs.find(tab => tab.fileId === fileId)?.name,
  })

  const foldersQuery = useFileFolders('active')
  // Provisional rows (optimistic create awaiting its server id) are excluded
  // here: everything downstream — move targets, subtree math, focus/upload
  // targeting — must never send a placeholder id to the server. The tree
  // renders them from its own folders query.
  const folders = React.useMemo(
    () => (foldersQuery.data ?? []).filter(folder => !isPendingId(folder.id)),
    [foldersQuery.data]
  )

  const { uploads, uploadsUnavailable, startUpload, retryUpload, dismissUpload } =
    useFileUploads(focusedFolderId)

  // Refs the org-switch handler reads: it must see the OUTGOING org and the
  // live upload set without re-subscribing the listener on every change.
  const orgIdRef = React.useRef(organizationId)
  orgIdRef.current = organizationId
  const cancelAllUploadsRef = React.useRef(() => {})
  cancelAllUploadsRef.current = () => {
    for (const item of uploads) dismissUpload(item.localId)
  }

  const createFolder = useCreateFolder()
  const moveFiles = useMoveFiles()
  const reparentFolder = useReparentFolder()
  const bulkArchive = useBulkArchiveFiles()

  const [draft, setDraft] = React.useState<TreeDraft | null>(null)
  const [moveSelection, setMoveSelection] = React.useState<TreeSelection | null>(null)
  const [archiveSelection, setArchiveSelection] = React.useState<TreeSelection | null>(null)
  const [confirmCloseId, setConfirmCloseId] = React.useState<string | null>(null)
  const [autoFocusFileId, setAutoFocusFileId] = React.useState<string | null>(null)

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

  // ── ⌘S saves the ACTIVE tab (Monaco registers its own inside the editor) ──
  React.useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 's') {
        e.preventDefault()
        if (tabs.activeId) void saver.saveNow(tabs.activeId, 'manual')
      }
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [tabs.activeId, saver])

  // ── Org switch: flush unsaved tails, then drop ephemeral editor state ─────
  React.useEffect(() => {
    const onOrgChange = () => {
      const drafts = useFileEditorStore.getState().drafts
      for (const fileId of Object.keys(drafts)) saver.cancelPending(fileId)
      // The switcher writes the new org to storage BEFORE dispatching, so the
      // outgoing org id has to ride along explicitly — otherwise these PUTs
      // would address the new tenant. Best-effort: the workspace is already
      // tearing down, so failures surface as a toast, not a blocked switch.
      const outgoingOrgId = orgIdRef.current
      const unsaved = Object.values(drafts).filter(isDraftDirty)
      if (outgoingOrgId && unsaved.length > 0) {
        void Promise.allSettled(
          unsaved.map(draft => filesAPI.saveContent(draft.fileId, draft.current, outgoingOrgId))
        ).then(results => {
          const failed = results.filter(r => r.status === 'rejected').length
          if (failed > 0) {
            toast.error(
              failed === 1
                ? 'An unsaved file could not be saved before switching organizations'
                : `${failed} unsaved files could not be saved before switching organizations`
            )
          }
        })
      }
      useFileEditorStore.getState().clearAll()
      // In-flight uploads belong to the outgoing org — their register step
      // would otherwise finalize under the new tenant's header.
      cancelAllUploadsRef.current()
      setFocusedFolderId(null)
      setArchivedOpen(false)
      setViewChoices({})
      setConfirmCloseId(null)
      setMoveSelection(null)
      setArchiveSelection(null)
      setDraft(null)
    }
    window.addEventListener('organization-changed', onOrgChange)
    window.addEventListener('organization-cleared', onOrgChange)
    return () => {
      window.removeEventListener('organization-changed', onOrgChange)
      window.removeEventListener('organization-cleared', onOrgChange)
    }
  }, [saver])

  // A folder that vanished (archived elsewhere) falls back to root — and takes
  // any draft aimed at it, which would otherwise have no row to render into.
  React.useEffect(() => {
    const known = foldersQuery.data
    if (!known) return
    if (focusedFolderId && !known.some(f => f.id === focusedFolderId)) setFocusedFolderId(null)
    if (draft?.parentId && !known.some(f => f.id === draft.parentId)) setDraft(null)
  }, [focusedFolderId, draft, foldersQuery.data])

  const downloadFile = React.useCallback(
    (fileId: string, fallbackName: string) => {
      void (async () => {
        try {
          const { blob, fileName } = await filesAPI.download(fileId)
          const url = URL.createObjectURL(blob)
          const anchor = document.createElement('a')
          anchor.href = url
          anchor.download = fileName ?? fallbackName
          document.body.appendChild(anchor)
          anchor.click()
          anchor.remove()
          // WebKit starts the transfer asynchronously — revoking in the same
          // task can strand a 0-byte download.
          setTimeout(() => URL.revokeObjectURL(url), 10_000)
          track('file_downloaded')
        } catch (e) {
          onMutationError('Failed to download file')(e)
        }
      })()
    },
    [onMutationError]
  )

  const handleFileRenamed = React.useCallback(
    (record: FileRecord) => {
      tabs.updateTabMeta(record)
      queryClient.setQueryData<FileContent>(
        fileContentKeys.file(organizationId, record.id),
        prev => (prev ? { ...prev, fileName: record.original_name } : prev)
      )
    },
    [tabs, queryClient, organizationId]
  )

  // ── Tab close (dirty tabs confirm; save-and-close flushes) ─────────────────
  const finalizeClose = React.useCallback(
    (fileId: string) => {
      saver.cancelPending(fileId)
      closeDraft(fileId)
      dropViewChoices([fileId])
      tabs.closeTab(fileId)
    },
    [saver, closeDraft, dropViewChoices, tabs]
  )

  const requestCloseTab = React.useCallback(
    (fileId: string) => {
      if (dirtyIds.has(fileId)) {
        // Hold the pending autosave while the user decides — otherwise
        // "Discard changes" can land after the debounce already persisted them.
        saver.cancelPending(fileId)
        setConfirmCloseId(fileId)
      } else {
        finalizeClose(fileId)
      }
    },
    [dirtyIds, finalizeClose, saver]
  )

  // ── Inline create (draft row in the tree) ─────────────────────────────────
  // The draft only exists as a row in the file tree, so a collapsed panel would
  // swallow the request silently — open it before arming one.
  const openDraft = React.useCallback(
    (kind: 'file' | 'folder', parentId: string | null) => {
      const shell = useShellStore.getState()
      shell.setShowPanel(true)
      if (!isMinSm) shell.setShowRail(true)
      setDraft({ kind, parentId })
    },
    [isMinSm]
  )

  // Fire-and-render: the draft input closes the moment the name commits. A
  // folder appears instantly as a provisional row (temp id, actions withheld)
  // that the server record replaces; a file rides the upload queue's
  // optimistic row and opens its editor tab when the record registers. On a
  // rejected create the draft re-arms with the typed name — a fix, not a
  // retype.
  const submitDraft = (name: string) => {
    if (!draft) return
    const { kind, parentId } = draft
    setDraft(null)
    if (kind === 'folder') {
      createFolder.mutate(
        { name, parent_id: parentId ?? undefined, tempId: `pending:folder-${nanoid(8)}` },
        {
          onSuccess: () => {
            track('file_folder_created')
            toast.success('Folder created')
          },
          onError: e => {
            // Re-arm with the typed name — unless the user already opened a
            // fresh draft, which must not be clobbered by a late failure.
            setDraft(prev => prev ?? { kind, parentId, initialName: name })
            onMutationError('Failed to create folder')(e)
          },
        }
      )
      return
    }
    const mime = getAttachmentTypeByName(name)?.mime ?? 'text/plain'
    // Seeded with a newline, not empty: presign validates file_size >= 1, so
    // a 0-byte object cannot be minted. The editor opens on a blank line.
    startUpload([new File(['\n'], name, { type: mime })], parentId, {
      onRegistered: record => {
        // Seed the content cache — a brand-new empty file needs no download.
        queryClient.setQueryData<FileContent>(fileContentKeys.file(organizationId, record.id), {
          fileName: record.original_name,
          contentType: record.content_type ?? mime,
          size: record.size,
          text: '\n',
        })
        track('file_created', { file_type: fileExtension(name) })
        tabs.openTab(record)
        setAutoFocusFileId(record.id)
      },
    })
  }

  // ── Move / archive (tree menus + dialogs) ──────────────────────────────────
  // The dialog closes immediately — the mutations patch the tree optimistically
  // and roll back on error, so there is nothing to wait behind a spinner for.
  const submitMove = (targetFolderId: string | null) => {
    const selection = moveSelection
    if (!selection) return
    setMoveSelection(null)
    void (async () => {
      try {
        if (selection.fileIds.length > 0) {
          await moveFiles.mutateAsync({ file_ids: selection.fileIds, target_folder_id: targetFolderId })
          track('files_moved', { count: selection.fileIds.length })
        }
        for (const folderId of selection.folderIds) {
          await reparentFolder.mutateAsync({ id: folderId, parentId: targetFolderId })
        }
        const count = selection.fileIds.length + selection.folderIds.length
        toast.success(count === 1 ? 'Moved' : `${count} items moved`)
      } catch (e) {
        onMutationError('Failed to move')(e)
      }
    })()
  }

  const moveDisabledIds = React.useMemo(() => {
    if (!moveSelection || moveSelection.folderIds.length === 0) return undefined
    const ids = new Set<string>()
    for (const folderId of moveSelection.folderIds) {
      for (const id of collectSubtreeIds(folders, folderId)) ids.add(id)
    }
    return ids
  }, [moveSelection, folders])

  const submitArchive = () => {
    const selection = archiveSelection
    if (!selection) return
    // Tabs whose file is going away must close too — a folder archive takes
    // its whole subtree, so any open tab homed inside it goes with it.
    const doomedFolders = new Set<string>()
    for (const folderId of selection.folderIds) {
      for (const id of collectSubtreeIds(folders, folderId)) doomedFolders.add(id)
    }
    const doomedTabs = tabs.tabs
      .filter(
        tab =>
          selection.fileIds.includes(tab.fileId) ||
          (tab.folderId != null && doomedFolders.has(tab.folderId))
      )
      .map(tab => tab.fileId)

    bulkArchive.mutate(
      {
        ...(selection.fileIds.length > 0 ? { file_ids: selection.fileIds } : {}),
        ...(selection.folderIds.length > 0 ? { folder_ids: selection.folderIds } : {}),
      },
      {
        onSuccess: result => {
          track('file_archived', { count: result.deleted.files })
          toast.success('Archived — restore any time from Archived')
          for (const fileId of doomedTabs) {
            saver.cancelPending(fileId)
            closeDraft(fileId)
          }
          dropViewChoices(doomedTabs)
          tabs.closeTabs(doomedTabs)
        },
        onError: onMutationError('Failed to archive'),
      }
    )
    setArchiveSelection(null)
  }

  const focusedFolder = focusedFolderId ? (folders.find(f => f.id === focusedFolderId) ?? null) : null
  const confirmCloseTab = confirmCloseId
    ? (tabs.tabs.find(tab => tab.fileId === confirmCloseId) ?? null)
    : null

  const value: FilesWorkspaceValue = {
    canEdit,
    archivedOpen,
    setArchivedOpen,
    viewChoices,
    setViewChoice,
    tabs: tabs.tabs,
    activeId: tabs.activeId,
    activeTab: tabs.activeTab,
    dirtyIds,
    openFile: tabs.openTab,
    activateTab: tabs.activateTab,
    requestCloseTab,
    updateTabName: tabs.updateTabName,
    saver,
    autoFocusFileId,
    folders,
    focusedFolder,
    setFocusedFolderId,
    uploads,
    uploadsUnavailable,
    startUpload,
    retryUpload,
    dismissUpload,
    downloadFile,
    handleFileRenamed,
    onMutationError,
    requestMove: setMoveSelection,
    requestArchive: setArchiveSelection,
    requestNewFile: folderId => openDraft('file', folderId),
    requestNewFolder: parentId => openDraft('folder', parentId),
    draft,
    commitDraft: submitDraft,
    cancelDraft: () => setDraft(null),
  }

  return (
    <FilesWorkspaceContext.Provider value={value}>
      {children}

      <ArchivedDialog open={archivedOpen} onOpenChange={setArchivedOpen} />

      <MoveDialog
        open={!!moveSelection}
        onOpenChange={open => {
          if (!open) setMoveSelection(null)
        }}
        title={
          moveSelection && moveSelection.fileIds.length + moveSelection.folderIds.length > 1
            ? `Move ${moveSelection.fileIds.length + moveSelection.folderIds.length} items`
            : `Move ${moveSelection?.label ?? ''}`
        }
        folders={folders}
        disabledIds={moveDisabledIds}
        pending={false}
        onSubmit={submitMove}
      />

      <AlertDialog
        open={!!archiveSelection}
        onOpenChange={open => {
          if (!open) setArchiveSelection(null)
        }}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {archiveSelection && archiveSelection.fileIds.length + archiveSelection.folderIds.length > 1
                ? `Archive ${archiveSelection.fileIds.length + archiveSelection.folderIds.length} items?`
                : archiveSelection?.folderIds.length
                  ? 'Archive folder?'
                  : 'Archive file?'}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {archiveSelection && archiveSelection.fileIds.length + archiveSelection.folderIds.length === 1 ? (
                <>
                  Moves <span className="font-mono">{archiveSelection.label}</span>
                  {archiveSelection.folderIds.length > 0 ? ' and everything inside it' : ''} to the
                  archive. You can restore it later from Archived.
                </>
              ) : (
                'Moves the selected items to the archive. You can restore them later from Archived.'
              )}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              className="bg-destructive text-destructive-foreground hover:bg-destructive/90"
              onClick={submitArchive}
            >
              Archive
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <AlertDialog
        open={!!confirmCloseId}
        onOpenChange={open => {
          if (!open) {
            // Dismissed without closing (Cancel/Escape/overlay): the file is
            // still open and still dirty, so re-arm the autosave we held.
            if (confirmCloseId && dirtyIds.has(confirmCloseId)) saver.scheduleSave(confirmCloseId)
            setConfirmCloseId(null)
          }
        }}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Unsaved changes</AlertDialogTitle>
            <AlertDialogDescription>
              <span className="font-mono">{confirmCloseTab?.name || 'This file'}</span>{' '}
              has changes that haven&apos;t been saved yet.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <Button
              type="button"
              variant="ghost"
              className="text-destructive hover:text-destructive"
              onClick={() => {
                if (confirmCloseId) finalizeClose(confirmCloseId)
                setConfirmCloseId(null)
              }}
            >
              Discard changes
            </Button>
            <AlertDialogAction
              onClick={() => {
                const fileId = confirmCloseId
                setConfirmCloseId(null)
                if (!fileId) return
                void saver.flushSave(fileId).then(ok => {
                  if (ok) finalizeClose(fileId)
                })
              }}
            >
              Save and close
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </FilesWorkspaceContext.Provider>
  )
}
